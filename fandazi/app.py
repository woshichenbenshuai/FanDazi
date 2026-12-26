import logging
import secrets
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from html import escape
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from mcp.server.auth.routes import build_metadata
from sqlalchemy import select
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .auth import OwnerAuth, random_id
from .bundle import doubao_zip
from .db import ROOT, Config, Progress, Recipe, database
from .importer import Importer, ModelConfig
from .kitchen import Dish, Kitchen, NeedsMaterial, UserError, summary
from .plugin import INSTRUCTIONS, create_plugin
from .transport import MAX_FILE

WEB = ROOT / "web"
log = logging.getLogger("fandazi")


def create_app(cfg=None):
    cfg = cfg or Config.load()
    sessions = database(cfg)
    kitchen = Kitchen(sessions)
    importer = Importer(sessions, cfg)
    auth = OwnerAuth(cfg, sessions)
    server = create_plugin(cfg, auth, kitchen, importer)
    mcp = server.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app):
        try:
            async with server.session_manager.run():
                yield
        finally:
            sessions.kw["bind"].dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.auth = auth
    app.state.kitchen = kitchen
    app.state.importer = importer
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=[urlsplit(cfg.base).hostname]
    )
    attempts = deque()
    jobs = {}
    busy = threading.Semaphore(1)

    def check(password):
        now = time.monotonic()
        while attempts and now - attempts[0] > 60:
            attempts.popleft()
        if len(attempts) >= 10:
            raise UserError("尝试次数过多，请稍后再试。")
        if not isinstance(password, str) or not secrets.compare_digest(
            password.encode(), cfg.password.encode()
        ):
            attempts.append(now)
            raise UserError("私人密码不正确，请重试。")

    def owner(request: Request):
        if cfg.local and request.client and request.client.host in ("127.0.0.1", "::1"):
            return True
        sid = request.cookies.get("xz_session")
        return bool(sid and auth.get("browser", sid))

    @app.middleware("http")
    async def limit(request, call_next):
        path = request.url.path
        if path.startswith("/api/"):
            if (
                request.headers.get("X-FanDazi") != "1"
                or request.headers.get("origin", cfg.base) != cfg.base
            ):
                return JSONResponse({"message": "请通过饭搭子主页重试。"}, 403)
            if path != "/api/login" and not owner(request):
                return JSONResponse({"message": "请先登录私人菜谱库。"}, 401)
        if request.method in ("POST", "PUT", "PATCH"):
            length = request.headers.get("content-length", "0")
            if not length.isdigit() or (path == "/api/collect" and not int(length)):
                return JSONResponse({"message": "请使用有明确大小的上传。"}, 411)
            if int(length) > (
                MAX_FILE + 1048576 if path == "/api/collect" else 512 * 1024
            ):
                return JSONResponse({"message": "上传内容过大，请压缩或分段。"}, 413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        # no-referrer makes Origin null on HTML form POSTs. Send only the
        # origin on the consent page, never the query containing the ticket.
        response.headers["Referrer-Policy"] = (
            "strict-origin"
            if path == "/consent" and request.method == "GET"
            else "no-referrer"
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        if path in ("/", "/consent"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; object-src 'none'; base-uri 'none'; img-src 'self' blob: data:; frame-ancestors 'none'"
            )
        return response

    @app.exception_handler(UserError)
    async def error(request, exc):
        return JSONResponse({"message": str(exc)}, 400)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"message": "请检查输入的格式和长度。"}, 422)

    @app.get("/.well-known/oauth-authorization-server")
    def discovery():
        # The SDK accepts public PKCE clients but defaults to advertising confidential clients only.
        options = server.settings.auth
        metadata = build_metadata(
            options.issuer_url,
            None,
            options.client_registration_options,
            options.revocation_options,
        )
        info = metadata.model_dump(mode="json", exclude_none=True)
        info["token_endpoint_auth_methods_supported"].append("none")
        return JSONResponse(info, headers={"Access-Control-Allow-Origin": "*"})

    @app.get("/.well-known/oauth-protected-resource")
    def resource():
        return {
            "resource": auth.resource,
            "authorization_servers": [cfg.base + "/"],
            "scopes_supported": ["kitchen"],
        }

    @app.get("/api/doubao.zip")
    def plugin_zip():
        if cfg.local:
            raise UserError("请先部署到可访问的 HTTPS 地址。")
        return Response(
            doubao_zip(auth.resource),
            media_type="application/zip",
            headers={"Content-Disposition": "attachment; filename=fandazi-doubao.zip"},
        )

    @app.get("/")
    def home():
        return FileResponse(WEB / "index.html")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/api/login")
    async def login(body: dict):
        check(body.get("password", ""))
        response = JSONResponse({"ok": True})
        response.set_cookie(
            "xz_session",
            auth.browser_login(),
            max_age=7 * 86400,
            secure=not cfg.local,
            httponly=True,
            samesite="strict",
        )
        return response

    @app.post("/api/logout")
    def logout(request: Request):
        auth.get("browser", request.cookies.get("xz_session", ""), True)
        response = JSONResponse({"ok": True})
        response.delete_cookie("xz_session")
        return response

    @app.get("/api/library")
    def library():
        return {
            **kitchen.search(),
            "drafts": importer.pending(),
            "model": importer.settings().public(),
            "mcp": auth.resource,
            "local": cfg.local,
            "clients": auth.connected(),
            "instructions": INSTRUCTIONS,
        }

    @app.post("/api/disconnect")
    def disconnect(data: dict):
        auth.disconnect(str(data.get("client", "")))
        return {"ok": True}

    @app.get("/api/recipes/{recipe_id}")
    def detail(recipe_id: str):
        with sessions() as db:
            r = db.get(Recipe, recipe_id)
            if not r:
                raise UserError("没有找到这道菜。")
            return {**summary(r), **r.content, "url": r.url, "feedback": r.note}

    @app.put("/api/recipes/{recipe_id}")
    def correct(recipe_id: str, dish: Dish):
        with sessions.begin() as db:
            p = db.scalar(select(Progress).where(Progress.id == 1).with_for_update())
            r = db.get(Recipe, recipe_id)
            if not r:
                raise UserError("没有找到这道菜。")
            if p.recipe_id == recipe_id and not p.finished:
                raise UserError("这道菜正在跟做中，请完成后再校对。")
            r.content = dish.model_dump()
            return summary(r)

    @app.put("/api/model")
    def model(config: ModelConfig):
        return importer.configure(config)

    @app.post("/api/model/test")
    def test_model(config: ModelConfig):
        return importer.configure(config, True)

    @app.delete("/api/model")
    def clear_model():
        importer.forget()
        return {"ok": True}

    def process(job, text, files, visual_only):
        def update(status):
            jobs[job] = {
                "state": "working",
                "message": status,
                "time": time.monotonic(),
            }

        try:
            result = importer.collect(text, files, update, visual_only=visual_only)
            state = "review" if "draft_id" in result else "done"
            jobs[job] = {"state": state, "time": time.monotonic(), **result}
        except UserError as e:
            jobs[job] = {
                "state": "error",
                "message": str(e),
                "supplement": isinstance(e, NeedsMaterial) and not files,
                "time": time.monotonic(),
            }
        except Exception as e:  # noqa: BLE001 - report a terminal job state without exposing request data
            log.error("Import failed (%s)", type(e).__name__)
            jobs[job] = {
                "state": "error",
                "message": "处理失败，未能保存，请检查素材和设置。",
                "time": time.monotonic(),
            }
        finally:
            busy.release()

    @app.post("/api/collect", status_code=202)
    async def collect(request: Request):
        if not busy.acquire(False):
            raise UserError("已有教程正在处理，请稍后再试。")
        try:
            files = []
            async with request.form(
                max_files=9, max_fields=4, max_part_size=100000
            ) as form:
                text = str(form.get("text", ""))
                visual_only = form.get("visual_only") == "1"
                total = 0
                for f in form.getlist("files"):
                    if not hasattr(f, "read"):
                        raise UserError("无法读取附件。")
                    data = await f.read()
                    total += len(data)
                    if total > MAX_FILE:
                        raise UserError("素材不能超过 96 MB。")
                    files.append((f.content_type or "", data))
            for k, v in list(jobs.items()):
                if time.monotonic() - v["time"] > 3600:
                    jobs.pop(k, None)
            job = random_id()
            jobs[job] = {
                "state": "working",
                "message": "正在检查素材",
                "time": time.monotonic(),
            }
            threading.Thread(
                target=process, args=(job, text, files, visual_only), daemon=True
            ).start()
            return {"job": job}
        except BaseException:
            busy.release()
            raise

    @app.get("/api/jobs/{job}")
    def status(job: str):
        state = jobs.get(job)
        if not state or time.monotonic() - state["time"] > 3600:
            raise UserError("任务已过期，请先查看菜谱库。")
        return state

    @app.get("/api/drafts/{draft_id}")
    def draft(draft_id: str):
        return importer.draft(draft_id)

    @app.post("/api/drafts/{draft_id}/review")
    def review(draft_id: str, dish: Dish):
        return importer.review(draft_id, dish)

    @app.delete("/api/drafts/{draft_id}")
    def discard(draft_id: str):
        importer.discard(draft_id)
        return {"ok": True}

    @app.get("/consent", response_class=HTMLResponse)
    def consent(ticket: str):
        info = auth.get("pending", ticket)
        if not info:
            raise UserError("连接已过期，请重试。")
        name = escape(info["name"])
        redirect = escape(info["params"]["redirect_uri"])
        return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
        <title>连接饭搭子</title><link rel="stylesheet" href="/static/style.css"><main class="gate"><form method="post" action="/consent" class="card form">
        <h2>将饭搭子连接至 {name}</h2><p>允许此应用查询和收藏菜谱、更新跟做进度、换算用量和记录口味。导入可能产生模型费用。仅授权你主动连接的应用。</p>
        <p>请核对回调地址<br><b>{redirect}</b></p><input type="hidden" name="ticket" value="{escape(ticket)}">
        <label>饭搭子私人密码<input type="password" name="password" required autocomplete="current-password"></label>
        <button class="primary">同意并连接</button><a href="/">取消</a></form></main></html>"""

    @app.post("/consent")
    async def approve(request: Request):
        if request.headers.get("origin", cfg.base) != cfg.base:
            raise UserError(
                "无法确认授权页来源。请关闭此页，回到发起连接的应用重新授权。"
            )
        async with request.form() as form:
            check(form.get("password", ""))
            return RedirectResponse(auth.consent(str(form.get("ticket", ""))), 303)

    app.mount("/static", StaticFiles(directory=WEB), name="static")
    app.mount("/", mcp)
    return app
