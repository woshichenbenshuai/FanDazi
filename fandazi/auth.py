"""Single-owner OAuth grants. MCP SDK handles discovery, DCR and PKCE."""

import json
import secrets
import time
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from sqlalchemy import delete, select

from .db import Grant
from .kitchen import UserError, digest


def random_id():
    return secrets.token_urlsafe(32)


class OwnerAuth:
    def __init__(self, cfg, sessions):
        self.cfg = cfg
        self.sessions = sessions
        self.cipher = Fernet(cfg.key)
        self.resource = cfg.base + "/mcp"

    def save(self, db, kind, key, client, ttl, data):
        db.add(
            Grant(
                key=digest(kind + ":" + key),
                kind=kind,
                client=client,
                expires=time.time() + ttl if ttl else float("inf"),
                data=self.cipher.encrypt(json.dumps(data).encode()).decode(),
            )
        )

    def get(self, kind, key, consume=False):
        with self.sessions.begin() as db:
            target = digest(kind + ":" + key)
            row = db.get(Grant, target)
            if not row or row.expires < time.time():
                return
            if (
                consume
                and db.execute(delete(Grant).where(Grant.key == target)).rowcount != 1
            ):
                return
            return json.loads(self.cipher.decrypt(row.data.encode()))

    def browser_login(self):
        sid = random_id()
        with self.sessions.begin() as db:
            db.execute(delete(Grant).where(Grant.expires < time.time()))
            self.save(db, "browser", sid, "owner", 86400 * 7, {"owner": True})
        return sid

    async def register_client(self, client_info):
        for addr in client_info.redirect_uris or []:
            url = urlsplit(str(addr))
            if (
                (
                    url.scheme != "https"
                    and not (
                        url.scheme == "http"
                        and url.hostname in ("localhost", "127.0.0.1", "::1")
                    )
                )
                or url.username
                or url.fragment
            ):
                raise RegistrationError(
                    "invalid_redirect_uri", "HTTPS or loopback required"
                )
        with self.sessions.begin() as db:
            db.execute(delete(Grant).where(Grant.expires < time.time()))
            self.save(
                db,
                "client",
                client_info.client_id,
                client_info.client_id,
                None,
                client_info.model_dump(mode="json"),
            )

    async def get_client(self, client_id):
        data = self.get("client", client_id)
        if data:
            return OAuthClientInformationFull.model_validate(data)

    async def authorize(self, client, params):
        if params.resource and params.resource.rstrip("/") != self.resource:
            raise AuthorizeError("invalid_request", "Wrong resource")
        ticket = random_id()
        with self.sessions.begin() as db:
            self.save(
                db,
                "pending",
                ticket,
                client.client_id,
                300,
                {
                    "client": client.client_id,
                    "name": client.client_name or "未命名应用",
                    "params": params.model_dump(mode="json"),
                },
            )
        return self.cfg.base + "/consent?ticket=" + ticket

    def consent(self, ticket):
        payload = self.get("pending", ticket, True)
        if not payload:
            raise UserError("授权请求已过期，请从 AI 重新连接。")
        params = AuthorizationParams.model_validate(payload["params"])
        code = random_id()
        data = AuthorizationCode(
            code=code,
            client_id=payload["client"],
            expires_at=time.time() + 120,
            resource=self.resource,
            scopes=["kitchen"],
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            subject="owner",
        )
        with self.sessions.begin() as db:
            self.save(
                db, "code", code, payload["client"], 120, data.model_dump(mode="json")
            )
        return construct_redirect_uri(
            str(params.redirect_uri), code=code, state=params.state
        )

    async def load_authorization_code(self, client, authorization_code):
        data = self.get("code", authorization_code)
        if data and data["client_id"] == client.client_id:
            return AuthorizationCode.model_validate(data)

    def issue(self, kind, value, client_id):
        access, refresh = random_id(), random_id()
        with self.sessions.begin() as db:
            result = db.execute(
                delete(Grant).where(
                    Grant.key == digest(kind + ":" + value),
                    Grant.client == client_id,
                    Grant.expires > time.time(),
                )
            )
            if result.rowcount != 1:
                raise TokenError("invalid_grant", "Expired or already exchanged")
            if kind == "refresh":
                db.execute(
                    delete(Grant).where(
                        Grant.kind == "access", Grant.client == client_id
                    )
                )
            for token, name, ttl in (
                (access, "access", 3600),
                (refresh, "refresh", 86400 * 30),
            ):
                self.save(
                    db,
                    name,
                    token,
                    client_id,
                    ttl,
                    {
                        "client_id": client_id,
                        "scopes": ["kitchen"],
                        "resource": self.resource,
                        "subject": "owner",
                        "expires_at": int(time.time()) + ttl,
                    },
                )
        return OAuthToken(
            access_token=access, refresh_token=refresh, expires_in=3600, scope="kitchen"
        )

    async def exchange_authorization_code(self, client, authorization_code):
        return self.issue("code", authorization_code.code, client.client_id)

    async def load_refresh_token(self, client, refresh_token):
        data = self.get("refresh", refresh_token)
        if data and data["client_id"] == client.client_id:
            return RefreshToken(token=refresh_token, **data)

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        return self.issue("refresh", refresh_token.token, client.client_id)

    async def load_access_token(self, token):
        data = self.get("access", token)
        if data:
            return AccessToken(token=token, **data)

    async def revoke_token(self, token):
        self.disconnect(token.client_id)

    def disconnect(self, client):
        with self.sessions.begin() as db:
            db.execute(
                delete(Grant).where(
                    Grant.client == client,
                    Grant.kind.in_(["pending", "code", "access", "refresh"]),
                )
            )

    def connected(self):
        with self.sessions() as db:
            ids = db.scalars(
                select(Grant.client)
                .where(
                    Grant.kind.in_(["access", "refresh"]), Grant.expires > time.time()
                )
                .distinct()
            ).all()
        return [
            {
                "id": c,
                "name": (self.get("client", c) or {}).get("client_name")
                or "未命名应用",
            }
            for c in ids
        ]
