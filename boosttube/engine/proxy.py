"""Proksilarni tahlil qilish, tekshirish va navbat bilan berish."""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import quote

import httpx

TEST_URL = "https://api.ipify.org?format=json"
_SCHEMES = {"http", "https", "socks4", "socks5", "socks5h"}


def _scheme(raw: str) -> str:
    s = raw.lower()
    if s == "socks5h":
        return "socks5"
    return s


@dataclass
class Proxy:
    scheme: str
    host: str
    port: int
    username: Optional[str] = None
    password: Optional[str] = None
    id: Optional[int] = None

    @property
    def key(self) -> str:
        cred = f"{self.username}:{self.password}@" if self.username else ""
        return f"{self.scheme}://{cred}{self.host}:{self.port}"

    @property
    def label(self) -> str:
        return f"{self.host}:{self.port}"

    @property
    def url(self) -> str:
        cred = ""
        if self.username:
            cred = quote(self.username, safe="") + ":" + quote(self.password or "", safe="") + "@"
        return f"{self.scheme}://{cred}{self.host}:{self.port}"

    def playwright(self) -> dict:
        scheme = "socks5" if self.scheme in ("socks4", "socks5") else self.scheme
        d = {"server": f"{scheme}://{self.host}:{self.port}"}
        if self.username:
            d["username"] = self.username
            d["password"] = self.password or ""
        return d

    def to_dict(self) -> dict:
        return {
            "id": self.id, "scheme": self.scheme, "host": self.host, "port": self.port,
            "username": self.username, "password": self.password,
        }


def row_to_proxy(row: dict) -> Proxy:
    return Proxy(
        scheme=row["scheme"], host=row["host"], port=int(row["port"]),
        username=row.get("username"), password=row.get("password"), id=row.get("id"),
    )


def parse_proxy_line(line: str) -> Optional[Proxy]:
    """Bitta qatorni Proxy ga aylantiradi. # bilan boshlangan izohlar None qaytaradi.

    Qo'llab-quvvatlanadigan formatlar:
      host:port
      host:port:user:pass
      user:pass@host:port
      http://host:port
      http://user:pass@host:port
      socks5://user:pass@host:port
    """
    s = (line or "").strip()
    if not s or s.startswith("#"):
        return None
    scheme = "http"
    if "://" in s:
        raw_scheme, s = s.split("://", 1)
        scheme = _scheme(raw_scheme.strip())
        if scheme not in _SCHEMES:
            raise ValueError(f"noma'lum protokol: {raw_scheme}")
    s = s.strip().strip("/")
    username = password = None
    if "@" in s:
        creds, hostport = s.rsplit("@", 1)
        if ":" in creds:
            username, password = creds.split(":", 1)
        else:
            username, password = creds, ""
    else:
        parts = s.split(":", 3)
        if len(parts) == 2:
            hostport = s
        elif len(parts) == 4:
            host, port_s, username, password = parts
            hostport = f"{host}:{port_s}"
        else:
            raise ValueError("format noto'g'ri")
    if ":" not in hostport:
        raise ValueError("port yo'q")
    host, port_s = hostport.rsplit(":", 1)
    host = host.strip().strip("[]")
    port_s = port_s.strip()
    if not host or not port_s.isdigit():
        raise ValueError("host yoki port noto'g'ri")
    port = int(port_s)
    if not (0 < port < 65536):
        raise ValueError("port diapazondan tashqarida")
    if username is not None:
        username = username.strip() or None
        if username is None:
            password = None
    if not re.match(r"^[A-Za-z0-9._:\-\[\]]+$", host):
        raise ValueError("host noto'g'ri")
    return Proxy(scheme=scheme, host=host, port=port, username=username, password=password)


def parse_many(text: str) -> tuple:
    """Matndan proksilar ro'yxatini ajratadi. (proxylar, xato_qatorlar)"""
    proxies = []
    bad = []
    seen = set()
    for line in (text or "").splitlines():
        line = line.split("#", 1)[0]  # qatordagi izohni olib tashlaymiz
        for raw in re.split(r"[\s,;]+", line):
            raw = raw.strip()
            if not raw:
                continue
            try:
                p = parse_proxy_line(raw)
            except ValueError:
                bad.append(raw)
                continue
            if p is None:
                continue
            if p.key in seen:
                continue
            seen.add(p.key)
            proxies.append(p)
    return proxies, bad


async def test_proxy(proxy: Proxy, timeout: float = 12.0) -> dict:
    """Proksi orqali ipify ga so'rov yuborib tekshiradi."""
    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(
            proxy=proxy.url,
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        ) as client:
            r = await client.get(TEST_URL)
        latency = int((time.perf_counter() - t0) * 1000)
        if r.status_code == 200:
            try:
                ip = r.json().get("ip")
            except Exception:
                ip = None
            return {"ok": True, "latency_ms": latency, "ip": ip}
        return {"ok": False, "error": f"HTTP {r.status_code}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": type(e).__name__}


class ProxyPool:
    """Navbatma-navbat proksi beradi va natijalarni DB ga yozadi."""

    def __init__(self, rows: list, db: Any = None):
        self.db = db
        self._items = [row_to_proxy(r) if isinstance(r, dict) else r for r in rows]
        self._idx = 0

    def __len__(self) -> int:
        return len(self._items)

    def next(self) -> Optional[Proxy]:
        if not self._items:
            return None
        p = self._items[self._idx % len(self._items)]
        self._idx += 1
        return p

    async def report(self, proxy: Optional[Proxy], reason: str) -> None:
        if proxy is None or proxy.id is None or self.db is None:
            return
        if reason == "ok":
            await self.db.proxy_ok(proxy.id)
        elif reason == "bot_check":
            await self.db.proxy_fail(proxy.id, dead=True)
        elif reason in ("timeout", "proxy"):
            await self.db.proxy_fail(proxy.id, dead=False)
        # "cancelled", "no_play", "error", "login", "no_button" — proksi aybdor emas
