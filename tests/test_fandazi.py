import base64
import hashlib
import io
import json
import subprocess
import time
from urllib.parse import parse_qs, urlsplit

import imageio_ffmpeg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from PIL import Image

from fandazi import importer, transport
from fandazi.app import create_app
from fandazi.db import Config
from fandazi.importer import ModelConfig, analyze
from fandazi.kitchen import UserError
from fandazi.media import video_parts
from fandazi.transport import fetch_source, request

URL = "https://kitchen.example"
HDR = {"X-FanDazi": "1"}
TEXT = "青菜汤\n食材：青菜100克、盐适量\n1. 烧开水，下青菜。\n2. 放盐煮熟。"
VALID = {
    "title": "番茄汤",
    "ingredients": [{"name": "番茄", "amount": 2, "unit": "个"}],
    "steps": [{"action": "煮番茄", "seconds": 1, "uses": ["番茄"]}],
}


@pytest.fixture
def app(tmp_path):
    return create_app(
        Config(
            URL,
            "sqlite:///" + (tmp_path / "test.db").as_posix(),
            "test-owner-password",
            Fernet.generate_key(),
        )
    )


@pytest.fixture
def client(app):
    with TestClient(app, base_url=URL) as c:
        c.headers.update(HDR)
        assert (
            c.post("/api/login", json={"password": "test-owner-password"}).status_code
            == 200
        )
        yield c


def test_cooking(app):
    k = app.state.kitchen
    assert len(k.search("炒鸡")["items"]) == 2
    assert k.search("炒鸡", tag="不辣")["items"][0]["id"] == "home"
    assert k.change("start", 0, "home")["number"] == 1
    assert k.ask("生抽")["ingredients"][0]["used_at"] == [5]
    assert k.current()["version"] == 1
    assert k.change("next", 1)["number"] == 2
    assert k.change("next", 1)["conflict"]
    assert k.change("back", 2)["number"] == 1
    with pytest.raises(UserError):
        k.change("back", 3)
    scale = k.change("scale", 3, ingredient="鸡肉", grams=250)
    assert scale["suggested_amounts"]["生抽"] == "7.5毫升"
    assert k.ask("生抽")["ingredients"][0]["original"] == "15毫升"
    for n in range(2, 9):
        assert k.change("next", n + 2)["number"] == n
    with pytest.raises(UserError):
        k.change("next", 11)
    assert k.change("finish", 11)["status"] == "finished"
    assert k.search(recently_cooked=True)["items"][0]["id"] == "home"
    k.change("feedback", 12, note="少放生抽")
    assert "少放生抽" in k.change("start", 13, "home")["say"]
    assert k.ask("生抽")["ingredients"][0]["scaled"] == "15毫升"
    with pytest.raises(UserError):
        k.change("start", 14, "linyi")
    assert k.change("restart", 14, "linyi")["feedback"] == ""


def wait_job(c, r):
    assert r.status_code == 202, r.text
    for _ in range(100):
        job = c.get("/api/jobs/" + r.json()["job"]).json()
        if job["state"] != "working":
            return job
        time.sleep(0.04)
    pytest.fail("job timeout")


def test_web(client):
    c = client
    assert c.get("/").status_code == 200
    assert (
        c.get("/api/library", headers={"origin": "https://elsewhere.test"}).status_code
        == 403
    )
    assert c.get("/api/library").json()["model"]["configured"] is False
    r = wait_job(c, c.post("/api/collect", data={"text": TEXT}))
    assert r["state"] == "done", r
    assert wait_job(c, c.post("/api/collect", data={"text": TEXT}))["duplicate"]
    url = "/api/recipes/" + r["recipe"]["id"]
    obj = c.get(url).json()
    obj["steps"][0]["action"] = "水开下青菜"
    assert c.put(url, json=obj).status_code == 200
    assert c.get(url).json()["steps"][0]["action"] == "水开下青菜"
    assert len(c.get("/api/library").json()["items"]) == 3
    assert c.post("/api/logout").status_code == 200
    assert c.get("/api/library").status_code == 401


def test_key_privacy_and_upload(client, monkeypatch):
    key = "unusable-example-001"
    cfg = {
        "provider": "relay",
        "base": "https://relay.example/v1",
        "key": key,
        "model": "test-vision",
        "audio_model": "",
    }
    captured = []

    def fake(url, body, headers):
        captured.append((url, json.loads(body), headers))
        return (
            200,
            "application/json",
            json.dumps(
                {"choices": [{"message": {"content": json.dumps(VALID)}}]}
            ).encode(),
            None,
        )

    monkeypatch.setattr(transport, "request", fake)
    r = client.put("/api/model", json=cfg)
    assert (
        r.status_code == 200
        and key not in r.text
        and key not in client.get("/api/library").text
    )
    assert (
        client.put(
            "/api/model", json={**cfg, "key": "", "base": "https://new.example/v1"}
        ).status_code
        == 400
    )
    assert client.post("/api/model/test", json={**cfg, "key": ""}).status_code == 200
    im = io.BytesIO()
    Image.new("RGB", (16, 16)).save(im, format="PNG")
    job = wait_job(
        client,
        client.post(
            "/api/collect", files=[("files", ("1.png", im.getvalue(), "image/png"))]
        ),
    )
    assert job["state"] == "done", job
    url, body, headers = captured[-1]
    assert (
        url == "https://relay.example/v1/chat/completions"
        and headers["Authorization"] == "Bearer " + key
    )
    assert body["messages"][0]["content"][1]["image_url"]["url"].startswith(
        "data:image/jpeg"
    )
    client.delete("/api/model")
    assert not client.get("/api/library").json()["model"]["configured"]


def test_links(app, monkeypatch):
    imp = app.state.importer
    imp.configure(ModelConfig(key="test-only"))
    monkeypatch.setattr(importer, "fetch_source", lambda u: ("公开内容", []))
    monkeypatch.setattr(importer, "post", lambda *a: json.dumps(VALID))
    first = imp.collect("复制打开 https://xhslink.com/example?utm_source=share ！", [])
    assert first["recipe"]["source"] == "小红书"
    assert imp.collect("https://xhslink.com/example", [])["duplicate"]
    assert app.state.kitchen.search(source="小红书")["items"][0]["title"] == "番茄汤"
    monkeypatch.setattr(importer, "post", lambda *a: '{"incomplete":true}')
    with pytest.raises(UserError):
        imp.collect("https://v.douyin.com/a", [])
    assert not app.state.kitchen.search(source="抖音")["items"]


def test_link_redirects(monkeypatch):
    for url in [
        "file:///video",
        "http://127.0.0.1",
        "http://[::1]",
        "http://192.168.0.1",
    ]:
        with pytest.raises(UserError):
            request(url)
    monkeypatch.setattr(
        transport, "request", lambda u: (200, "text/html", "请先登录".encode(), None)
    )
    with pytest.raises(UserError):
        fetch_source("https://example.com")
    monkeypatch.setattr(
        transport,
        "request",
        lambda u: (
            200,
            "text/html",
            b'<script type="application/ld+json">{"recipeInstructions":["step one"]}</script>',
            None,
        ),
    )
    assert "step one" in fetch_source("https://example.com")[0]


def test_video(tmp_path, monkeypatch):
    clip = tmp_path / "in.mp4"
    subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=orange:size=240x160:rate=8",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=16000:cl=mono",
            "-t",
            "2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(clip),
        ],
        check=True,
    )
    data = clip.read_bytes()
    frames, audio, duration = video_parts(data)
    assert len(frames) >= 2 and audio[:4] == b"RIFF" and duration == 2
    assert video_parts(data, native=True)[0][0]["type"] == "video_url"
    monkeypatch.setattr(
        importer,
        "post",
        lambda cfg, route, payload=None, fields=None: (
            "煮番茄" if fields else json.dumps(VALID)
        ),
    )
    assert (
        analyze(ModelConfig(key="test"), "", [("video/mp4", data)], lambda s: None)[0]
        .steps[0]
        .seconds
        == 1
    )
    with pytest.raises(UserError):
        video_parts(b"no video")


def test_mcp_auth_and_tools(client):
    c = client
    assert c.post("/mcp", json={}).status_code == 401
    assert (
        c.get("/.well-known/oauth-authorization-server").json()["issuer"].rstrip("/")
        == URL
    )
    redirect = "https://assistant.example/return"
    r = c.post(
        "/register",
        json={
            "client_name": "Test AI",
            "redirect_uris": [redirect],
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        },
    )
    assert r.status_code == 201, r.text
    cid = r.json()["client_id"]
    verifier = "test-verifier-" + "a" * 50
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    r = c.get(
        "/authorize",
        params={
            "client_id": cid,
            "redirect_uri": redirect,
            "state": "ok",
            "response_type": "code",
            "scope": "kitchen",
            "code_challenge_method": "S256",
            "code_challenge": challenge,
            "resource": URL + "/mcp",
        },
        follow_redirects=False,
    )
    assert r.status_code in [302, 303], r.text
    ticket = parse_qs(urlsplit(r.headers["location"]).query)["ticket"][0]
    form = c.get("/consent", params={"ticket": ticket})
    assert "Test AI" in form.text
    assert form.headers["referrer-policy"] == "strict-origin"
    assert 'action="/consent"' in form.text
    assert c.get("/").headers["referrer-policy"] == "no-referrer"
    for origin in ("null", "https://elsewhere.example"):
        assert (
            c.post(
                "/consent",
                headers={"Origin": origin},
                data={"ticket": ticket, "password": "test-owner-password"},
                follow_redirects=False,
            ).status_code
            == 400
        )
    r = c.post(
        "/consent",
        headers={"Origin": URL},
        data={"ticket": ticket, "password": "test-owner-password"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["referrer-policy"] == "no-referrer"
    code = parse_qs(urlsplit(r.headers["location"]).query)["code"][0]
    payload = {
        "client_id": cid,
        "code": code,
        "redirect_uri": redirect,
        "grant_type": "authorization_code",
        "code_verifier": verifier,
        "resource": URL + "/mcp",
    }
    response = c.post("/token", data=payload)
    assert response.status_code == 200, response.text
    assert c.post("/token", data=payload).status_code == 400
    headers = {
        "Authorization": "Bearer " + response.json()["access_token"],
        "Accept": "application/json, text/event-stream",
    }

    def call(method, params):
        r = c.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        )
        assert r.status_code == 200, r.text
        return r.json()["result"]

    assert "serverInfo" in call(
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        },
    )
    assert len(call("tools/list", {})["tools"]) == 5

    def tool(name, **args):
        result = call("tools/call", {"name": name, "arguments": args})
        assert not result.get("isError"), result
        return json.loads(result["content"][0]["text"])

    assert tool("search_recipes", query="炒鸡")["total"] == 2
    assert tool("cook", action="start", recipe_id="home", version=0)["number"] == 1
    assert tool("cook", action="next", version=1)["number"] == 2
    answer = tool("ask_recipe", ingredient="生抽")
    assert answer["ingredients"][0]["used_at"] == [5]
    assert answer["related_steps"] == [
        {"number": 5, "action": "沿锅边淋入生抽，翻炒均匀。"}
    ]
    assert tool("current_step")["number"] == 2
    refresh = c.post(
        "/token",
        data={
            "client_id": cid,
            "grant_type": "refresh_token",
            "refresh_token": response.json()["refresh_token"],
            "resource": URL + "/mcp",
        },
    )
    assert refresh.status_code == 200, refresh.text
    headers["Authorization"] = "Bearer " + refresh.json()["access_token"]
    assert tool("current_step")["number"] == 2
    assert c.post("/api/disconnect", json={"client": cid}).status_code == 200
    assert c.post("/mcp", headers=headers, json={}).status_code == 401
