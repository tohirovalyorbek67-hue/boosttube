"""BoostTube engine: brauzer orqali ko'rish / watch time / live / obunachi yuborish."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class EngineContext:
    browser: Any    # BrowserManager
    db: Any         # Database
    cfg: Any        # Config
