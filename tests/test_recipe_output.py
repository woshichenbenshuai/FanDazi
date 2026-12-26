import base64
import io
import json
import time

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from PIL import Image

from fandazi import douyin, importer
from fandazi.app import create_app
from fandazi.db import Config, Draft
from fandazi.importer import ModelConfig, analyze
from fandazi.kitchen import NeedsMaterial, UserError
from fandazi.media import frame_content
from fandazi.recipe_output import ReviewRequired, parse_dish


def test_normalize_recipe_without_inventing_details():
    raw = {
        "菜名": "白菜汤",
        "作者": None,
        "标签": "家常，清淡",
        "食材": [
            "白菜 200 克",
            {"名称": "生抽", "用量": "半勺"},
            {"name": "油", "amount": "适量"},
            {"name": "盐", "amount": "1.5克"},
        ],
        "步骤": [
            {"操作": "洗净白菜", "时间点": "00:09", "火候": None},
            {
                "instruction": "放油和生抽煮汤",
                "seconds": "00:01:02",
                "heat": "小火",
                "uses": "油、生抽",
            },
            {"action": "加盐", "seconds": 1500},
        ],
        "注意事项": ["注意火候", "少盐"],
    }
    wrapped = "整理如下\n```json\n" + json.dumps({"recipe": raw}) + "\n```"
    dish = parse_dish(wrapped, 80, "")
    assert (
        dish.title == "白菜汤" and dish.author == "" and dish.tags == ["家常", "清淡"]
    )
    assert [i.name for i in dish.ingredients] == ["白菜", "生抽", "油", "盐"]
    assert [i.amount for i in dish.ingredients] == [200, None, None, 1.5]
    assert [i.original for i in dish.ingredients] == ["200 克", "半勺", "适量", "1.5克"]
    assert [s.seconds for s in dish.steps] == [9, 62, None]
    assert dish.steps[0].uses == ["白菜"] and dish.steps[1].uses == ["油", "生抽"]
    assert dish.notes == "注意火候\n少盐"


def test_relay_text_parts_and_string_steps(monkeypatch):
    raw = {
        "title": "蛋汤",
        "ingredients": {"鸡蛋": "2个", "水": "适量"},
        "steps": ["鸡蛋打散", {"action": "水开倒入蛋液", "seconds": "20"}],
    }
    monkeypatch.setattr(
        importer, "post", lambda *a: [{"type": "text", "text": json.dumps(raw)}]
    )
    dish, _ = analyze(ModelConfig(key="test"), "蛋汤", [], lambda message: None)
    assert dish.ingredients[0].amount == 2 and dish.steps[1].seconds is None


@pytest.mark.parametrize(
    "answer",
    [
        "未能识别出食谱",
        '{"title":"标题"}',
        '{"title":"菜名","ingredients":["食材名"],"steps":["一句简短操作"]}',
        '{"title":"蛋汤","ingredients":["鸡蛋"],"steps":["请关注我们"]}',
        '{"title":"蛋汤","ingredients":[],"steps":["水开下蛋"]}',
        '{"title":"蛋汤","ingredients":["鸡蛋"],"steps":["水开下蛋"]',
    ],
)
def test_no_broken_recipe_saved(answer):
    with pytest.raises(ReviewRequired) as error:
        parse_dish(answer, 10, "提示")
    assert error.value.draft["answer"] == answer
    with pytest.raises(NeedsMaterial):
        parse_dish('{"incomplete":true}', 10, "")


@pytest.mark.parametrize("size", [(450, 800), (800, 450)])
def test_subtitle_sampling(size, monkeypatch):
    buf = io.BytesIO()
    Image.new("RGB", size, "orange").save(buf, "JPEG")
    frames = [(i * 1.5, buf.getvalue()) for i in range(168)]
    assert len(frame_content(frames[:3], captions=True)) == 6
    assert len(frame_content(frames, captions=False)) == 48
    monkeypatch.setattr(importer, "video_parts", lambda *args: (frames, b"wav", 252))
    calls = []

    def fake(cfg, route, payload=None, fields=None):
        calls.append(route)
        if fields:
            raise UserError("未启用转写")
        content = payload["messages"][0]["content"]
        assert len([c for c in content if c["type"] == "image_url"]) == 24
        assert sum("字幕区域" in c.get("text", "") for c in content) == 12
        image = base64.b64decode(content[-1]["image_url"]["url"].split(",")[1])
        with Image.open(io.BytesIO(image)) as sheet:
            assert 740 <= sheet.width <= 1000 and sheet.height <= 1600
        return '{"title":"南瓜汤","ingredients":["南瓜"],"steps":["煮南瓜"]}'

    monkeypatch.setattr(importer, "post", fake)
    dish, notice = analyze(
        ModelConfig(key="test"), "", [("video/mp4", b"data")], lambda _: None
    )
    assert notice in dish.notes and "口播转写未成功" in notice
    assert calls == ["/audio/transcriptions", "/chat/completions"]


def test_visual_review_persists_and_deduplicates(tmp_path, monkeypatch):
    url = "https://v.douyin.com/example/"
    direct = "https://www.douyin.com/video/1234567890123456789"
    cfg = Config(
        "https://cook.example",
        "sqlite:///" + (tmp_path / "draft.db").as_posix(),
        "test-only-password",
        Fernet.generate_key(),
    )
    calls = []
    raw = "未识别的菜谱格式 <img src=x>"

    def video(data, native, speech):
        assert not native and not speech
        return [(0, b"frame")], None, 60

    def model(cfg, route, payload=None, fields=None):
        calls.append(route)
        assert not fields
        return raw

    monkeypatch.setattr(
        douyin,
        "resolve",
        lambda url: douyin.Clip(
            direct, "作者甲", "做汤", "https://example.org/temporary"
        ),
    )
    monkeypatch.setattr(douyin, "download", lambda clip: [("video/mp4", b"data")])
    monkeypatch.setattr(importer, "video_parts", video)
    monkeypatch.setattr(importer, "post", model)

    def collect(c):
        r = c.post("/api/collect", data={"text": url, "visual_only": "1"})
        assert r.status_code == 202
        for _ in range(100):
            result = c.get("/api/jobs/" + r.json()["job"]).json()
            if result["state"] != "working":
                return result
            time.sleep(0.02)
        pytest.fail("job timeout")

    options = {"base_url": cfg.base, "headers": {"X-FanDazi": "1"}}
    app = create_app(cfg)
    with TestClient(app, **options) as c:
        c.post("/api/login", json={"password": cfg.password})
        imp = app.state.importer
        imp.configure(ModelConfig(key="test", audio_model="not-changed"))
        state = collect(c)
        assert state["state"] == "review" and "answer" not in state
        assert imp.settings().audio_model == "not-changed"
        key = state["draft_id"]
        assert collect(c)["draft_id"] == key
        assert imp.collect(direct, [])["draft_id"] == key
        with imp.sessions() as db:
            assert raw not in db.get(Draft, key).payload
        assert len(app.state.kitchen.search()["items"]) == 2

    with TestClient(create_app(cfg), **options) as c:
        path = "/api/drafts/" + key
        assert c.get(path).status_code == 401
        c.post("/api/login", json={"password": cfg.password})
        lib = c.get("/api/library")
        assert lib.json()["drafts"][0]["id"] == key and raw not in lib.text
        draft = c.get(path).json()
        assert draft["answer"] == raw and draft["author"] == "作者甲"
        assert c.post(path + "/review", json={}).status_code == 422
        data = {
            "title": "菜汤",
            "ingredients": [{"name": "青菜"}],
            "steps": [{"action": "煮熟青菜", "seconds": 10}],
        }
        result = c.post(path + "/review", json=data).json()
        recipe = c.get("/api/recipes/" + result["recipe"]["id"]).json()
        assert recipe["url"] == url.rstrip("/") and recipe["author"] == "作者甲"
        assert recipe["source"] == "抖音" and "未使用口播" in recipe["notes"]
        assert c.post(path + "/review", json=data).status_code == 400
        assert c.get("/api/library").json()["drafts"] == []
        assert collect(c)["duplicate"]
    assert calls == ["/chat/completions"]


def test_repeated_ingredient_actions_are_distinguishable(tmp_path, monkeypatch):
    cfg = Config(
        "https://cook.example",
        "sqlite:///" + (tmp_path / "answer.db").as_posix(),
        "test-only-password",
        Fernet.generate_key(),
    )
    app = create_app(cfg)
    imp = app.state.importer
    kitchen = app.state.kitchen
    imp.configure(ModelConfig(key="test"))
    raw = {
        "title": "凉拌黄瓜",
        "ingredients": ["黄瓜", "醋"],
        "steps": [
            "拍碎黄瓜",
            "淋入一半醋",
            {"action": "拌匀", "uses": ["黄瓜", "醋"]},
            "最后淋入剩下的醋",
        ],
    }
    monkeypatch.setattr(importer, "post", lambda *a: json.dumps(raw))
    recipe = imp.collect("做凉拌黄瓜", [])["recipe"]
    before = kitchen.change("start", 0, recipe["id"])
    query = kitchen.ask("醋")
    assert query["ingredients"][0]["used_at"] == [2, 3, 4]
    assert query["related_steps"] == [
        {"number": 2, "action": "淋入一半醋"},
        {"number": 3, "action": "拌匀"},
        {"number": 4, "action": "最后淋入剩下的醋"},
    ]
    assert kitchen.ask("盐")["related_steps"] == []
    assert "related_steps" not in kitchen.ask()
    assert kitchen.current() == before


def test_expiry_and_discard(tmp_path, monkeypatch):
    cfg = Config(
        "https://cook.example",
        "sqlite:///" + (tmp_path / "temp.db").as_posix(),
        "test-only-password",
        Fernet.generate_key(),
    )
    imp = create_app(cfg).state.importer
    imp.configure(ModelConfig(key="test"))
    monkeypatch.setattr(importer, "post", lambda *a: "无法整理")
    first = imp.collect("测试文字", [])["draft_id"]
    imp.discard(first)
    assert imp.pending() == []
    key = imp.collect("测试文字", [])["draft_id"]
    with imp.sessions.begin() as db:
        db.get(Draft, key).created -= 86401
    with pytest.raises(UserError):
        imp.draft(key)
    assert imp.pending() == []
