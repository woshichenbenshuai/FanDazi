import json

import pytest
from cryptography.fernet import Fernet

from fandazi import douyin, importer, transport
from fandazi.app import create_app
from fandazi.db import Config, Recipe
from fandazi.importer import ModelConfig
from fandazi.kitchen import NeedsMaterial, UserError

VID = "1234567890123456789"
SHARE = "https://v.douyin.com/example/"
PAGE = f"https://www.iesdouyin.com/share/video/{VID}/"
DIRECT = f"https://www.douyin.com/video/{VID}"
PLAY = "https://aweme.snssdk.com/play/?signed=temporary"
MEDIA = "https://cdn.example/video.mp4"


def html(vid=VID):
    video = {"play_addr": {"url_list": [PLAY]}}
    item = {
        "aweme_id": vid,
        "author": {"nickname": "菜谱作者"},
        "desc": "蒸豆腐",
        "video": video,
    }
    res = {"status_code": 0, "item_list": [{"aweme_id": "other"}, item]}
    data = {"loaderData": {"layout": None, "video_(id)/page": {"videoInfoRes": res}}}
    return (
        "<script>window._ROUTER_DATA = " + json.dumps(data) + ";alert(1)</script>"
    ).encode()


@pytest.fixture
def imp(tmp_path):
    cfg = Config(
        "https://cook.example",
        "sqlite:///" + (tmp_path / "test.sqlite").as_posix(),
        "test-only-password",
        Fernet.generate_key(),
    )
    instance = create_app(cfg).state.importer
    instance.configure(ModelConfig(key="dummy"))
    return instance


def test_share_to_recipe_and_deduplication(imp, monkeypatch):
    calls = []

    def request(url, headers=None):
        calls.append(url)
        if url.startswith("https://v.douyin.com/"):
            assert "Mobile" in headers["User-Agent"]
            return 302, "text/html", b"", PAGE + "?share=abc"
        if url.startswith(PAGE):
            assert "Mobile" in headers["User-Agent"]
            return 200, "text/html", html(), None
        if url == PLAY:
            return 302, "text/plain", b"", MEDIA
        assert url == MEDIA
        return 200, "video/mp4", b"video", None

    monkeypatch.setattr(transport, "request", request)

    def video(data, native, speech):
        assert data == b"video" and not native and speech
        return [{"type": "image_url"}], b"audio", 60

    def model(settings, route, payload=None, fields=None):
        calls.append(route)
        if fields:
            return "豆腐放锅里蒸"
        content = payload["messages"][0]["content"]
        assert "口播转写：豆腐放锅里蒸" in content[0]["text"]
        assert "作品简介：蒸豆腐" in content[0]["text"]
        assert content[1]["type"] == "image_url"
        return json.dumps(
            {
                "title": "蒸豆腐",
                "ingredients": [{"name": "豆腐"}],
                "steps": [{"action": "蒸熟"}],
            }
        )

    monkeypatch.setattr(importer, "video_parts", video)
    monkeypatch.setattr(importer, "post", model)
    first = imp.collect(r"复制打开抖音 https\://v.douyin.com/example/ 11/30", [])
    assert first["recipe"]["source"] == "抖音"
    with imp.sessions() as db:
        saved = db.get(Recipe, first["recipe"]["id"])
        assert saved.url == SHARE.rstrip("/")
        assert saved.content["author"] == "菜谱作者"
        assert "signed=" not in json.dumps(saved.content)
    count = len(calls)
    assert imp.collect(SHARE, [])["duplicate"]
    assert imp.collect(DIRECT, [])["duplicate"]
    assert len(calls) == count
    assert imp.collect("https://v.douyin.com/another/", [])["duplicate"]
    assert calls.count(MEDIA) == calls.count("/chat/completions") == 1
    assert calls.count("/audio/transcriptions") == 1


@pytest.mark.parametrize(
    "body",
    [
        b"<html>title only</html>",
        html("99"),
        b"<script>window._ROUTER_DATA = bad()</script>",
    ],
)
def test_missing_video_is_not_sent_to_model(imp, monkeypatch, body):
    monkeypatch.setattr(
        transport, "request", lambda *a, **kw: (200, "text/html", body, None)
    )
    monkeypatch.setattr(
        importer, "post", lambda *a, **kw: pytest.fail("unexpected model call")
    )
    with pytest.raises(NeedsMaterial, match="抖音"):
        imp.collect(DIRECT, [])


def test_redirect_safety(monkeypatch):
    def redirect(url, **kwargs):
        assert url == SHARE
        return 302, "text/html", b"", "https://douyin.com.example/video/" + VID

    monkeypatch.setattr(transport, "request", redirect)
    with pytest.raises(UserError):
        douyin.resolve(SHARE)
    monkeypatch.undo()
    with pytest.raises(UserError, match="公开"):
        douyin.download(douyin.Clip(DIRECT, "", "", "https://127.0.0.1/a"))


def test_transcript_failure_is_visible(monkeypatch):
    monkeypatch.setattr(
        importer, "video_parts", lambda *a: ([{"type": "image_url"}], b"wav", 10)
    )

    def model(cfg, route, payload=None, fields=None):
        if fields:
            raise UserError("转写失败")
        assert "未获得口播" in payload["messages"][0]["content"][0]["text"]
        return (
            '{"title":"炒菜","ingredients":[{"name":"菜"}],"steps":[{"action":"炒熟"}]}'
        )

    monkeypatch.setattr(importer, "post", model)
    dish, notice = importer.analyze(
        ModelConfig(key="dummy"), "", [("video/mp4", b"x")], lambda _: None
    )
    assert "口播转写未成功" in notice and notice in dish.notes
