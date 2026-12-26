import io
import json
import zipfile

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from fandazi import transport
from fandazi.app import create_app
from fandazi.db import Config
from fandazi.importer import ModelConfig, analyze
from fandazi.kitchen import UserError


def test_package_and_persistence(tmp_path):
    cfg = Config(
        "https://cook.example",
        "sqlite:///" + (tmp_path / "persist.sqlite").as_posix(),
        "test-only-user-password",
        Fernet.generate_key(),
    )
    app = create_app(cfg)
    with TestClient(app, base_url=cfg.base, headers={"X-FanDazi": "1"}) as c:
        assert c.get("/api/doubao.zip").status_code == 401
        c.post("/api/login", json={"password": cfg.password})
        data = c.get("/api/doubao.zip").content
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            assert len(z.namelist()) == 3
            assert (
                json.loads(z.read("mcp.json"))["mcpServers"]["fandazi"]["url"]
                == cfg.base + "/mcp"
            )
            assert all(cfg.password.encode() not in z.read(f) for f in z.namelist())
        assert (
            "none"
            in c.get("/.well-known/oauth-authorization-server").json()[
                "token_endpoint_auth_methods_supported"
            ]
        )
        assert app.state.kitchen.change("start", 0, "linyi")["number"] == 1
        assert app.state.kitchen.change("next", 1)["number"] == 2
        r = c.get("/api/recipes/linyi").json()
        assert c.put("/api/recipes/linyi", json=r).status_code == 400
    restarted = create_app(cfg)
    with TestClient(restarted, base_url=cfg.base):
        assert restarted.state.kitchen.current()["number"] == 2


def test_stream_and_relay_error(monkeypatch):
    cfg = ModelConfig(
        provider="qwen",
        key="dummy",
        model="qwen3.8-omni-flash",
        base="https://example.aliyuncs.com/compatible-mode/v1",
    )

    def stream(url, body, headers):
        payload = json.loads(body)
        assert payload["stream"] is True and payload["modalities"] == ["text"]
        obj = json.dumps(
            {
                "title": "菜汤",
                "ingredients": [{"name": "白菜"}],
                "steps": [{"action": "煮熟"}],
            }
        )
        raw = b"".join(
            b"data: "
            + json.dumps({"choices": [{"delta": {"content": s}}]}).encode()
            + b"\n\n"
            for s in (obj[:10], obj[10:])
        )
        return 200, "text/event-stream", raw + b"data: [DONE]\n", None

    monkeypatch.setattr(transport, "request", stream)
    assert analyze(cfg, "材料", [], lambda _: None)[0].title == "菜汤"
    monkeypatch.setattr(
        transport, "request", lambda *a: (403, "text/plain", b"dummy", None)
    )
    with pytest.raises(UserError) as e:
        analyze(cfg, "材料", [], lambda _: None)
    assert "dummy" not in str(e.value)


def test_postgres(tmp_path):
    embedded_postgres = pytest.importorskip("embedded_postgres")
    with embedded_postgres.get_server(tmp_path / "pgdata") as pg:
        cfg = Config(
            "https://cook.example",
            pg.get_uri().replace("postgresql://", "postgresql+psycopg://", 1),
            "test-only-user-password",
            Fernet.generate_key(),
        )
        app = create_app(cfg)
        with TestClient(app, base_url=cfg.base, headers={"X-FanDazi": "1"}) as c:
            assert (
                c.post("/api/login", json={"password": cfg.password}).status_code == 200
            )
            assert len(c.get("/api/library").json()["items"]) == 2
            assert app.state.kitchen.change("start", 0, "home")["number"] == 1
            assert app.state.kitchen.change("next", 1)["number"] == 2
            assert app.state.kitchen.ask("生抽")["ingredients"][0]["used_at"] == [5]
            assert app.state.kitchen.change("next", 1)["conflict"]
            assert (
                app.state.kitchen.change("feedback", 2, note="少放盐")["feedback"]
                == "少放盐"
            )
            assert app.state.kitchen.change("finish", 3)["status"] == "finished"
            assert (
                app.state.kitchen.search(recently_cooked=True)["items"][0]["id"]
                == "home"
            )
