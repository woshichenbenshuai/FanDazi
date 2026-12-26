import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import uvicorn
from cryptography.fernet import Fernet
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path.cwd()))
from fandazi import importer
from fandazi.app import create_app
from fandazi.db import Config


def check_oauth_form(browser, base):
    """Drive a real HTML form. TestClient alone does not implement Origin policy."""
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.set_default_timeout(8000)
    callback = "http://127.0.0.1:54161/callback"
    page.route(callback + "**", lambda route: route.fulfill(body="test callback"))
    try:
        registration = page.request.post(
            base + "/register",
            data={
                "client_name": "Test kitchen",
                "redirect_uris": [callback],
                "token_endpoint_auth_method": "none",
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
            },
        )
        assert registration.status == 201
        query = urlencode(
            {
                "client_id": registration.json()["client_id"],
                "redirect_uri": callback,
                "scope": "kitchen",
                "resource": base + "/mcp",
                "response_type": "code",
                "state": "browser-check",
                "code_challenge": "a" * 43,
                "code_challenge_method": "S256",
            }
        )
        page.goto(base + "/authorize?" + query)
        page.locator('input[name="password"]').fill("temp-test-password")
        with page.expect_response(
            lambda r: r.request.method == "POST" and urlsplit(r.url).path == "/consent"
        ) as result:
            page.get_by_role("button", name="同意并连接").click()
        res = result.value
        sent = res.request.headers
        print("Consent POST", res.status, "Origin", sent.get("origin"))
        assert res.status == 303 and sent.get("origin") == base
        assert "ticket" not in sent.get("referer", "")
        assert urlsplit(res.url).query == ""
        page.wait_for_url(callback + "**")
        params = parse_qs(urlsplit(page.url).query)
        assert params["state"] == ["browser-check"] and params.get("code")
    finally:
        page.close()


out = Path.cwd() / "test-previews"
out.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as td:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    app = create_app(
        Config(
            url,
            "sqlite:///" + (Path(td) / "temp.db").as_posix(),
            "temp-test-password",
            Fernet.generate_key(),
            True,
        )
    )
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", proxy_headers=False))
    t = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    t.start()
    deadline = time.monotonic() + 12
    while not server.started:
        if time.monotonic() > deadline or not t.is_alive():
            raise RuntimeError("Test service did not start")
        time.sleep(0.05)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        check_oauth_form(b, url)
        page = b.new_page(viewport={"width": 1440, "height": 930})
        page.set_default_timeout(5500)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on(
            "console", lambda e: print("browser", e.text) if e.type == "error" else None
        )
        page.goto(url)
        page.wait_for_selector("#app:visible")
        assert page.locator(".logo").inner_text().strip() == "饭搭子"
        assert "饭搭子" in page.title()
        for w, h in [(1440, 900), (390, 844), (320, 690), (768, 860)]:
            page.set_viewport_size({"width": w, "height": h})
            page.screenshot(path=str(out / f"preview-{w}.png"), full_page=True)
            assert page.evaluate(
                "document.documentElement.scrollWidth<=window.innerWidth"
            ), w
        page.set_viewport_size({"width": 390, "height": 844})
        page.click("#settings")
        page.select_option("select[name=provider]", "relay")
        page.screenshot(path=str(out / "relay.png"))
        assert page.locator("input[name=base]").is_editable()
        page.click("#close")
        page.click("button[data-mode=video]")
        page.screenshot(path=str(out / "video.png"), full_page=True)
        page.click("button[data-mode=text]")
        page.click("#example")
        page.click("#save")
        page.wait_for_selector("#modalBody .detail ol")
        page.screenshot(path=str(out / "detail.png"))
        page.get_by_text("校对菜谱").click()
        page.locator("#modalBody input").first.fill("番茄鸡蛋")
        page.get_by_text("保存校对").click()
        page.wait_for_selector("#modalBody .detail ol")
        page.click("#close")
        page.click("#bookTab")
        page.fill("#search", "番茄")
        assert page.locator("#list .recipe").count() == 1
        page.click("#homeTab")
        page.click("#connect")
        page.wait_for_selector(".connectUri")
        page.click("#close")
        page.click("#settings")
        page.select_option("select[name=provider]", "relay")
        page.fill("input[name=base]", "https://relay.example/v1")
        page.fill("input[name=key]", "example-test-only")
        page.fill("input[name=model]", "test-vision")
        page.fill("input[name=audio_model]", "test-audio")
        page.click("#apply")
        page.wait_for_selector("#dialog", state="hidden")
        page.reload()
        page.wait_for_selector("#modelStatus.ready")
        page.route(
            "**/api/collect", lambda r: r.fulfill(status=202, json={"job": "demo"})
        )
        page.route(
            "**/api/jobs/demo",
            lambda r: r.fulfill(
                json={"state": "error", "message": "抖音未提供视频", "supplement": True}
            ),
        )
        share = "分享 https://v.douyin.com/example/"
        page.fill("#text", share)
        page.wait_for_selector("#visualOnly:visible")
        page.check("#visualOnly")
        with page.expect_request("**/api/collect") as captured:
            page.click("#save")
        assert 'name="visual_only"' in captured.value.post_data
        page.wait_for_selector("#supplement:visible")
        with page.expect_file_chooser():
            page.click("button[data-file=image]")
        assert page.input_value("#text") == share
        assert page.locator("#drop").is_visible()
        assert not page.locator("#supplement").is_visible()
        page.click("#clear")
        page.click("button[data-mode=text]")
        page.unroute("**/api/collect")
        assert page.locator("#visualOnly").is_hidden()
        calls = []

        def reply(cfg, route, payload):
            calls.append(route)
            return '<img src=x onerror="alert(1)">请校对菜谱'

        importer.post = reply
        page.fill("#text", "请整理鸡蛋汤")
        page.click("#save")
        page.wait_for_selector("#modalBody pre")
        assert page.locator("#modalBody pre img").count() == 0
        page.reload()
        page.click("#drafts button")
        page.wait_for_selector("#modalBody pre")
        assert page.evaluate(
            "document.querySelector('#dialog').scrollWidth <= document.querySelector('#dialog').clientWidth"
        )
        page.get_by_label("菜名", exact=True).fill("鸡蛋汤")
        page.get_by_label("食材", exact=True).fill("鸡蛋")
        page.get_by_label("原始用量", exact=False).fill("2个")
        page.get_by_label("第 1 步", exact=True).fill("打散鸡蛋")
        page.get_by_role("button", name="添加步骤").click()
        page.get_by_label("第 2 步", exact=True).fill("加水煮熟")
        page.screenshot(path=str(out / "review.png"))
        page.get_by_role("button", name="保存到我的菜谱").click()
        page.wait_for_selector("#modalBody .detail ol")
        assert page.locator("#modalBody ol li").count() == 2
        assert page.locator("#drafts").is_hidden()
        assert calls == ["/chat/completions"]
        page.click("#close")
        page.click("#settings")
        assert page.input_value("input[name=key]") == ""
        assert page.input_value("input[name=audio_model]") == "test-audio"
        page.route(
            "**/api/model/test", lambda r: r.fulfill(json={"message": "文字连接成功"})
        )
        page.click("#test")
        page.wait_for_selector("#modelMsg[data-tone=success]")
        page.once("dialog", lambda dialog: dialog.accept())
        page.click("#forget")
        page.wait_for_selector("#dialog", state="hidden")
        assert page.locator("#modelStatus.ready").count() == 0
        assert not errors, errors
        print("web checks passed")
        b.close()
    server.should_exit = True
    t.join(3)
