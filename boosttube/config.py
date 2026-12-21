"""Konfiguratsiya: .env va muhit o'zgaruvchilaridan o'qiladi."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None or v.strip() == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on", "ha")


@dataclass
class Config:
    bot_token: str
    owner_ids: set = field(default_factory=set)
    data_dir: Path = BASE_DIR / "data"
    port: int = 8080
    public_url: str = ""
    webhook_secret: str = ""
    max_workers: int = 2
    default_watch_seconds: int = 45
    default_live_minutes: int = 10
    max_views_per_job: int = 200
    proxy_test_concurrency: int = 15
    auto_install_browser: bool = True
    low_bandwidth: bool = True
    smm_api_url: str = ""
    smm_api_key: str = ""
    force_polling: bool = False
    allow_claim: bool = True
    log_level: str = "INFO"
    browsers_dir: Path = BASE_DIR / ".browsers"

    @property
    def smm_enabled(self) -> bool:
        return bool(self.smm_api_url and self.smm_api_key)

    @property
    def accounts_dir(self) -> Path:
        return self.data_dir / "accounts"


def load_config() -> Config:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("XATO: BOT_TOKEN ko'rsatilmagan. .env fayliga BOT_TOKEN=... yozing.")

    owners = set()
    for part in os.getenv("OWNER_ID", "").replace(";", ",").split(","):
        part = part.strip()
        if part.isdigit():
            owners.add(int(part))

    public_url = (os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    browsers_dir = Path(os.getenv("BROWSERS_DIR", str(BASE_DIR / ".browsers")))
    if browsers_dir.exists():
        # Playwright brauzerlari loyiha ichida bo'lsa, o'shani ishlatamiz
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(browsers_dir))

    return Config(
        bot_token=token,
        owner_ids=owners,
        data_dir=Path(os.getenv("DATA_DIR", str(BASE_DIR / "data"))),
        port=_int("PORT", 8080),
        public_url=public_url,
        # Telegram secret_token faqat [A-Za-z0-9_-] belgilarni qabul qiladi
        # (Render generateValue base64 '+' va '/' berishi mumkin — tozalaymiz)
        webhook_secret=re.sub(r"[^A-Za-z0-9_-]", "", os.getenv("WEBHOOK_SECRET", "").strip()),
        max_workers=max(1, _int("MAX_WORKERS", 2)),
        default_watch_seconds=max(10, _int("DEFAULT_WATCH_SECONDS", 45)),
        default_live_minutes=max(1, _int("DEFAULT_LIVE_MINUTES", 10)),
        max_views_per_job=max(1, _int("MAX_VIEWS_PER_JOB", 200)),
        proxy_test_concurrency=max(1, _int("PROXY_TEST_CONCURRENCY", 15)),
        auto_install_browser=_bool("AUTO_INSTALL_BROWSER", True),
        low_bandwidth=_bool("LOW_BANDWIDTH", True),
        smm_api_url=os.getenv("SMM_API_URL", "").strip(),
        smm_api_key=os.getenv("SMM_API_KEY", "").strip(),
        force_polling=_bool("FORCE_POLLING", False),
        allow_claim=_bool("ALLOW_CLAIM", True),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
        browsers_dir=browsers_dir,
    )
