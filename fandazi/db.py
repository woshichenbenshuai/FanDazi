from __future__ import annotations

import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from dotenv import load_dotenv
from sqlalchemy import JSON, Float, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


@dataclass
class Config:
    base: str
    database: str
    password: str
    key: bytes
    local: bool = False

    @classmethod
    def load(cls):
        directory = ROOT / "data"
        directory.mkdir(mode=0o700, exist_ok=True)
        base = os.getenv("PUBLIC_URL", "http://127.0.0.1:8765").rstrip("/")
        local = base in ("http://127.0.0.1:8765", "http://localhost:8765")
        url = urlsplit(base)
        if not local and (
            url.scheme != "https"
            or not url.hostname
            or url.path
            or url.username
            or url.query
            or url.fragment
        ):
            raise RuntimeError("PUBLIC_URL 应为独立 HTTPS 域名，不带路径。")

        def secret(name, generate):
            value = os.getenv(name)
            if value:
                return value
            if not local:
                raise RuntimeError(f"线上部署请先设置 {name}")
            file = directory / name.lower()
            if not file.exists():
                with open(
                    os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
                ) as out:
                    out.write(generate())
            return file.read_text().strip()

        password = secret("OWNER_PASSWORD", lambda: secrets.token_urlsafe(24))
        if len(password) < 16:
            raise RuntimeError("请使用至少 16 位的私人密码。")
        key = secret("MASTER_KEY", lambda: Fernet.generate_key().decode()).encode()
        Fernet(key)
        database = (
            os.getenv("DATABASE_URL")
            or "sqlite:///" + (directory / "recipes.sqlite").as_posix()
        )
        return cls(base, database, password, key, local)


class Base(DeclarativeBase):
    pass


class Recipe(Base):
    __tablename__ = "recipes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    source: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text, default="")
    content: Mapped[dict] = mapped_column(JSON)
    created: Mapped[float] = mapped_column(Float, default=time.time)
    last_cooked: Mapped[float] = mapped_column(Float, default=0)
    note: Mapped[str] = mapped_column(Text, default="")


class Draft(Base):
    __tablename__ = "recipe_drafts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    link_hash: Mapped[str] = mapped_column(String(64))
    created: Mapped[float] = mapped_column(Float, default=time.time)
    payload: Mapped[str] = mapped_column(Text)


class Progress(Base):
    __tablename__ = "progress"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    recipe_id: Mapped[str] = mapped_column(String(36), default="")
    step: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = mapped_column(Integer, default=0)
    ratio: Mapped[float] = mapped_column(Float, default=1.0)
    finished: Mapped[bool] = mapped_column(default=True)
    started: Mapped[float] = mapped_column(Float, default=0)


class History(Base):
    __tablename__ = "history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    recipe_id: Mapped[str] = mapped_column(String(36))
    started: Mapped[float] = mapped_column(Float)
    finished: Mapped[float] = mapped_column(Float, default=time.time)
    ratio: Mapped[float] = mapped_column(Float)


class Setting(Base):
    __tablename__ = "settings"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class Grant(Base):
    __tablename__ = "grants"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    client: Mapped[str] = mapped_column(String(256))
    expires: Mapped[float] = mapped_column(Float)
    data: Mapped[str] = mapped_column(Text)


def database(cfg):
    engine = create_engine(
        cfg.database,
        pool_pre_ping=True,
        connect_args={"check_same_thread": False}
        if cfg.database.startswith("sqlite")
        else {},
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions.begin() as db:
        if not db.get(Progress, 1):
            db.add(Progress(id=1))
            from .kitchen import examples

            db.add_all(examples())
    return sessions
