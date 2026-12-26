"""Read the public Douyin mobile share page. Never run scripts or use cookies."""

import json
import re
from dataclasses import dataclass
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from . import transport
from .kitchen import UserError

MOBILE = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
REDIRECTS = (301, 302, 303, 307, 308)
UNAVAILABLE = (
    "抖音分享页没有提供可读取的公开视频。请保留链接，补充视频、录屏或步骤截图。"
)
VIDEO_PATH = re.compile(r"/(?:share/)?video/([0-9]{8,24})/?$")
STATE = re.compile(r"^\s*window\._ROUTER_DATA\s*=\s*")


@dataclass(frozen=True)
class Clip:
    permalink: str
    author: str
    description: str
    playback: str


def supports(url):
    u = transport.parts(url)
    return u.hostname == "v.douyin.com" or (
        transport.platform(url) == "抖音" and bool(VIDEO_PATH.fullmatch(u.path))
    )


def _parse(html, video_id):
    soup = BeautifulSoup(html.decode("utf-8", "replace"), "html.parser")
    for tag in soup.find_all("script"):
        script = tag.string or ""
        marker = STATE.match(script)
        if not marker:
            continue
        try:
            state, _ = json.JSONDecoder().raw_decode(script, marker.end())
            for entry in state["loaderData"].values():
                if not isinstance(entry, dict) or "videoInfoRes" not in entry:
                    continue
                result = entry["videoInfoRes"]
                if result.get("status_code", 0) != 0:
                    continue
                for item in result.get("item_list", []):
                    # Never pick a recommended video in place of the shared work.
                    if str(item.get("aweme_id")) != video_id:
                        continue
                    video = item["video"]
                    urls = video["play_addr"]["url_list"]
                    if not isinstance(urls, list):
                        continue
                    for src in urls[:5]:
                        if isinstance(src, str) and src.startswith("https://"):
                            return Clip(
                                f"https://www.douyin.com/video/{video_id}",
                                str((item.get("author") or {}).get("nickname") or "")[
                                    :60
                                ],
                                str(item.get("desc") or "")[:2000],
                                src,
                            )
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
            continue
    raise UserError(UNAVAILABLE)


def resolve(url):
    """Follow the share redirects, keeping the item ID for deduplication."""
    seen = set()
    target = None
    for _ in range(6):
        u = transport.parts(url)
        if transport.platform(url) != "抖音":
            break
        match = VIDEO_PATH.fullmatch(u.path)
        if match:
            if target and target != match[1]:
                break
            target = match[1]
            if u.hostname != "www.iesdouyin.com" or not u.path.startswith("/share/"):
                url = f"https://www.iesdouyin.com/share/video/{target}/"
        elif u.hostname != "v.douyin.com":
            break
        if url in seen:
            break
        seen.add(url)
        status, mime, data, location = transport.request(url, headers=MOBILE)
        if status in REDIRECTS and location:
            url = urljoin(url, location)
            continue
        if status == 200 and target and mime in ("text/html", "application/xhtml+xml"):
            return _parse(data, target)
        break
    raise UserError(UNAVAILABLE)


def download(clip):
    # Playback links expire. Only the permalink and creator go into the recipe.
    url = clip.playback
    for _ in range(5):
        if transport.parts(url).scheme != "https":
            break
        status, mime, data, location = transport.request(url)
        if status in REDIRECTS and location:
            url = urljoin(url, location)
            continue
        if status == 200 and mime.startswith("video/") and data:
            return [(mime, data)]
        break
    raise UserError(
        "已找到抖音作品，但暂时无法读取视频。请稍后重试，或补充视频和步骤截图。"
    )
