"""YouTube cookie fayllarini Playwright storage_state formatiga keltirish."""
from __future__ import annotations

import json
from typing import Optional

_COOKIE_KEYS = ("name", "value", "domain", "path", "secure", "httpOnly", "expires", "sameSite")


def _clean_cookie(c: dict) -> Optional[dict]:
    if not isinstance(c, dict):
        return None
    name = c.get("name")
    value = c.get("value")
    domain = c.get("domain") or c.get("host")
    if not name or value is None or not domain:
        return None
    out = {
        "name": str(name),
        "value": str(value),
        "domain": str(domain),
        "path": str(c.get("path") or "/"),
        "secure": bool(c.get("secure", True)),
        "httpOnly": bool(c.get("httpOnly", False)),
    }
    exp = c.get("expires", c.get("expirationDate"))
    try:
        if exp is not None and float(exp) > 0:
            out["expires"] = float(exp)
        else:
            out["expires"] = -1
    except (TypeError, ValueError):
        out["expires"] = -1
    same = c.get("sameSite")
    if same in ("Strict", "Lax", "None"):
        out["sameSite"] = same
    return out


def _parse_netscape(text: str) -> list:
    cookies = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        parts = s.split("\t")
        if len(parts) < 7:
            continue
        domain, flag, path, secure, expires, name, value = parts[:7]
        if flag.upper() == "TRUE" and not domain.startswith("."):
            domain = "." + domain
        try:
            exp = float(expires) if expires.strip().isdigit() and float(expires) > 0 else -1
        except ValueError:
            exp = -1
        cookies.append({
            "name": name, "value": value, "domain": domain, "path": path or "/",
            "secure": secure.upper() == "TRUE", "httpOnly": False, "expires": exp,
        })
    return cookies


def normalize_storage_state(raw_text: str) -> dict:
    """JSON (storage_state yoki cookie ro'yxati) yoki Netscape cookies.txt ni qabul qiladi.

    Playwright storage_state ko'rinishidagi dict qaytaradi: {"cookies": [...], "origins": []}
    """
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("Fayl bo'sh")
    cookies: list = []
    origins: list = []
    if text[0] in "[{":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise ValueError(f"JSON noto'g'ri: {e.msg}") from None
        if isinstance(data, dict) and isinstance(data.get("cookies"), list):
            for c in data["cookies"]:
                cc = _clean_cookie(c)
                if cc:
                    cookies.append(cc)
            origins = data.get("origins") or []
        elif isinstance(data, list):
            for c in data:
                cc = _clean_cookie(c)
                if cc:
                    cookies.append(cc)
        else:
            raise ValueError("Cookie JSON formati noto'g'ri (cookies ro'yxati kerak)")
    else:
        cookies = _parse_netscape(text)
    if not cookies:
        raise ValueError("Cookie topilmadi (.json yoki Netscape cookies.txt yuboring)")
    has_youtube = any("youtube.com" in c["domain"] or "google.com" in c["domain"] for c in cookies)
    if not has_youtube:
        raise ValueError("Bu faylda YouTube/Google cookie'lari yo'q")
    return {"cookies": cookies, "origins": origins}
