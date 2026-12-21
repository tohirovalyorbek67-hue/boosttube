"""YouTube havolalarini tahlil qilish va video ma'lumotini olish."""
from __future__ import annotations

import re
from typing import Optional
from urllib.parse import parse_qs, quote, urlparse

import httpx

ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
}


def _video(vid: str) -> dict:
    return {"kind": "video", "id": vid, "url": f"https://www.youtube.com/watch?v={vid}"}


def parse_youtube(text: str) -> Optional[dict]:
    """Havola yoki ID dan {kind, id, url} qaytaradi. Noto'g'ri bo'lsa None.

    kind: video | shorts | live | channel
    """
    if not text:
        return None
    t = text.strip().strip("<>\"'")
    if not t:
        return None
    if ID_RE.match(t):
        return _video(t)
    if "youtube.com" not in t and "youtu.be" not in t:
        return None
    if not re.match(r"^https?://", t, re.I):
        t = "https://" + t
    try:
        u = urlparse(t)
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if host not in YOUTUBE_HOSTS:
        return None
    parts = [p for p in (u.path or "/").split("/") if p]

    if host.endswith("youtu.be"):
        if parts and ID_RE.match(parts[0]):
            return _video(parts[0])
        return None

    if parts[:1] == ["watch"] and len(parts) == 1:
        vid = (parse_qs(u.query).get("v") or [""])[0]
        return _video(vid) if ID_RE.match(vid) else None
    if len(parts) >= 2 and parts[0] == "shorts" and ID_RE.match(parts[1]):
        return {"kind": "shorts", "id": parts[1], "url": f"https://www.youtube.com/shorts/{parts[1]}"}
    if len(parts) >= 2 and parts[0] == "live" and ID_RE.match(parts[1]):
        return {"kind": "live", "id": parts[1], "url": f"https://www.youtube.com/watch?v={parts[1]}"}
    if len(parts) >= 2 and parts[0] == "embed" and ID_RE.match(parts[1]):
        return _video(parts[1])
    if len(parts) >= 3 and parts[0] == "v" and ID_RE.match(parts[1]):
        return _video(parts[1])
    # Kanal havolalari: /@handle, /channel/UC..., /c/name, /user/name
    if parts and parts[0].startswith("@") and len(parts[0]) > 1:
        name = parts[0]
        return {"kind": "channel", "id": name.lower(), "url": f"https://www.youtube.com/{name}"}
    if len(parts) >= 2 and parts[0] in ("channel", "c", "user"):
        name = parts[1]
        return {"kind": "channel", "id": f"{parts[0]}/{name}".lower(), "url": f"https://www.youtube.com/{parts[0]}/{name}"}
    return None


async def fetch_video_info(url: str, timeout: float = 8.0):
    """oEmbed orqali (title, author) qaytaradi. Ulanmasa (None, None)."""
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.get(
                "https://www.youtube.com/oembed",
                params={"url": url, "format": "json"},
                headers={"User-Agent": "Mozilla/5.0"},
            )
        if r.status_code == 200:
            d = r.json()
            return d.get("title"), d.get("author_name")
    except Exception:
        pass
    return None, None
