"""Public source pages and provider requests use isolated connections, without cookies."""

import ipaddress
import json
import re
import socket
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit

import certifi
import urllib3
from bs4 import BeautifulSoup

from .kitchen import UserError

MAX_FILE = 96 * 1024 * 1024


def parts(url, provider=False):
    try:
        u = urlsplit(url)
        if (
            not u.hostname
            or u.username is not None
            or u.password is not None
            or u.scheme not in ("http", "https")
            or "\\" in url
            or any(c.isspace() for c in url)
        ):
            raise ValueError
        if provider and (u.scheme != "https" or u.query or u.fragment):
            raise ValueError
        if not provider and u.port not in (None, 80, 443):
            raise ValueError
        if u.port == 0:
            raise ValueError
        return u
    except ValueError:
        raise UserError("请输入有效的公网地址，模型接口须为 HTTPS 基础地址。") from None


def request(url, body=None, headers=None):
    provider = body is not None
    u = parts(url, provider)
    host = u.hostname.encode("idna").decode()
    port = u.port or (443 if u.scheme == "https" else 80)
    try:
        addresses = [
            a[4][0] for a in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        ]
        for address in addresses:
            ip = ipaddress.ip_address(address)
            if not ip.is_global or ip.is_multicast or getattr(ip, "ipv4_mapped", None):
                raise UserError("只允许访问公开的网络地址。")
        ip = next((a for a in addresses if ":" not in a), addresses[0])
        # Connect to the verified address. Keep the original name for TLS, SNI and Host.
        if u.scheme == "https":
            pool = urllib3.HTTPSConnectionPool(
                ip,
                port,
                assert_hostname=host,
                server_hostname=host,
                cert_reqs="CERT_REQUIRED",
                ca_certs=certifi.where(),
            )
        else:
            pool = urllib3.HTTPConnectionPool(ip, port)
        path = quote(u.path or "/", safe="/%~!$&'()*+,-.:;=@") + (
            "?" + quote(u.query, safe="/?%~!$&'()*+,-.:;=@") if u.query else ""
        )
        with pool:
            reply = pool.urlopen(
                "POST" if provider else "GET",
                path,
                body=body,
                headers={
                    "Host": u.netloc.encode("idna").decode(),
                    "User-Agent": "FanDazi/1.0",
                    "Accept-Encoding": "identity",
                    **(headers or {}),
                },
                timeout=urllib3.Timeout(connect=7, read=240 if provider else 18),
                preload_content=False,
                redirect=False,
                retries=False,
            )
            try:
                mime = reply.headers.get("Content-Type", "").split(";")[0].lower()
                limit = (
                    MAX_FILE
                    if not provider and mime.startswith(("video/", "image/"))
                    else 4 * 1024 * 1024
                )
                size = reply.headers.get("Content-Length", "")
                if size.isdecimal() and len(size) < 20 and int(size) > limit:
                    raise UserError("内容太大，请缩短视频或分段上传。")
                data = reply.read(limit + 1, decode_content=False)
                if len(data) > limit:
                    raise UserError("内容太大，请缩短视频或分段上传。")
                return reply.status, mime, data, reply.headers.get("Location")
            finally:
                reply.close()
    except (OSError, UnicodeError, urllib3.exceptions.HTTPError, IndexError):
        raise UserError(
            "模型接口连接失败，请检查地址和网络。"
            if provider
            else "无法读取该链接，请补充截图、录屏或完整步骤。"
        ) from None


def extract_url(text):
    m = re.search(r'https?://[^\s<>"，。；！、【】（）《》]+', text)
    return m[0].rstrip(".,!?)]'") if m else ""


def canonical(url):
    u = parts(url)
    params = [
        (k, v)
        for k, v in parse_qsl(u.query)
        if not k.startswith(("utm_", "share_", "xsec_"))
        and k
        not in (
            "spm_id_from",
            "source",
            "timestamp",
            "token",
            "sign",
            "signature",
            "from",
            "is_from_webapp",
            "vd_source",
        )
    ]
    return urlunsplit(
        (u.scheme, u.netloc.lower(), u.path.rstrip("/"), urlencode(sorted(params)), "")
    )


def platform(url):
    host = parts(url).hostname.lower()
    for domain, label in [
        ("xiaohongshu.com", "小红书"),
        ("xhslink.com", "小红书"),
        ("douyin.com", "抖音"),
        ("iesdouyin.com", "抖音"),
        ("bilibili.com", "哔哩哔哩"),
        ("b23.tv", "哔哩哔哩"),
    ]:
        if host == domain or host.endswith("." + domain):
            return label
    return host[:120]


def fetch_source(url):
    video = False
    for _ in range(6):
        status, mime, data, redirect = request(url)
        if status in (301, 302, 303, 307, 308) and redirect:
            url = urljoin(url, redirect)
            continue
        if status != 200:
            break
        if mime.startswith(("video/", "image/")):
            return "", [(mime, data)]
        if video:
            break
        if mime == "text/plain":
            return data.decode("utf8", "replace")[:20000], []
        if mime not in ("text/html", "application/xhtml+xml"):
            break
        soup = BeautifulSoup(data, "html.parser")
        main = soup.select_one("article,main") or soup
        text = main.get_text(" ", strip=True)[:16000]
        meta = soup.select_one(
            'meta[property="og:description"],meta[name="description"]'
        )
        if meta:
            text = meta.get("content", "")[:4000] + "\n" + text
        for script in soup.select('script[type="application/ld+json"]')[:10]:
            if "recipeInstructions" in script.get_text():
                text = script.get_text()[:18000] + "\n" + text[:2000]
                return text, []
        vid = soup.select_one(
            'video[src],video source[src],meta[property="og:video"],meta[property="og:video:url"]'
        )
        src = (vid.get("src") or vid.get("content")) if vid else None
        if src:
            url = urljoin(url, src)
            video = True
            continue
        if len(text) >= 30 and not any(
            k in text[:180]
            for k in (
                "安全验证",
                "验证码",
                "访问受限",
                "请先登录",
                "登录后查看",
                "页面不存在",
                "请打开APP",
            )
        ):
            return text, []
        break
    raise UserError("链接没有可读的完整教程。请保留链接并补充截图、视频或做法文字。")


def post(settings, route, payload=None, fields=None):
    if fields:
        body, mime = urllib3.encode_multipart_formdata(fields)
    else:
        body = json.dumps(payload, ensure_ascii=False).encode()
        mime = "application/json"
    status, _, raw, _ = request(
        settings.base + route,
        body,
        {"Authorization": "Bearer " + settings.key, "Content-Type": mime},
    )
    if status != 200:
        if status in (401, 403):
            raise UserError("接口拒绝了请求，请检查 API Key 和模型权限。")
        if status == 429:
            raise UserError("接口额度不足或调用过快，请检查额度并稍后重试。")
        if fields:
            raise UserError(
                f"语音转写失败（{status}），请检查转写模型，或选择仅画面模式再试。"
            )
        raise UserError(
            f"模型请求失败（{status}），请核对接口地址、模型名和多模态支持。"
        )
    try:
        if raw.lstrip().startswith((b"data:", b":")):
            chunks = []
            for line in raw.splitlines():
                if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                    continue
                for choice in json.loads(line[5:]).get("choices", []):
                    chunks.append(choice["delta"].get("content") or "")
            return "".join(chunks)
        result = json.loads(raw)
        return result["text"] if fields else result["choices"][0]["message"]["content"]
    except (KeyError, TypeError, ValueError, IndexError):
        raise UserError(
            "模型返回格式不兼容，请使用支持 Chat Completions 的服务。"
        ) from None
