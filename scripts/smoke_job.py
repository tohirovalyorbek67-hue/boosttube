"""Vazifa (run_view_job) va obunachi (subscribe_one) engine larini haqiqiy YouTube da tekshirish."""
import asyncio
import json
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from boosttube import yt  # noqa: E402
from boosttube.config import load_config  # noqa: E402
from boosttube.db import Database  # noqa: E402
from boosttube.engine import EngineContext, subs, views  # noqa: E402
from boosttube.engine.browser import BrowserManager  # noqa: E402

URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"


class DummyProgress:
    def __init__(self):
        self.ok = 0
        self.failed = 0
        self.reasons = Counter()
        self.workers = 0
        self.proxies = 0
        self.dirty = False

    def note(self, workers=0, proxies=0):
        self.workers = workers
        self.proxies = proxies
        self.dirty = True

    async def record(self, reason):
        if reason == "ok":
            self.ok += 1
        else:
            self.failed += 1
            self.reasons[reason] += 1
        self.dirty = True


async def main() -> int:
    cfg = load_config()
    tmp = Path(tempfile.mkdtemp(prefix="bt_smoke_"))
    cfg.data_dir = tmp
    db = Database(tmp / "smoke.db")
    await db.init()
    bm = BrowserManager(cfg.auto_install_browser)
    ctx = EngineContext(browser=bm, db=db, cfg=cfg)

    print("oembed:", await yt.fetch_video_info(URL))

    job = {"id": 1, "type": "views", "url": URL, "params": {"count": 2, "workers": 1, "watch_seconds": 16}}
    t0 = time.time()
    summary = await views.run_view_job(job, ctx, DummyProgress(), asyncio.Event())
    print(f"run_view_job: {summary} in {time.time() - t0:.1f}s")

    # Obunachi engine: yaroqsiz cookie bilan — 'login' qaytarishi kerak (crash emas)
    state = {
        "cookies": [
            {"name": "SID", "value": "invalid", "domain": ".youtube.com", "path": "/", "secure": True, "httpOnly": True, "expires": -1},
            {"name": "HSID", "value": "invalid", "domain": ".youtube.com", "path": "/", "secure": True, "httpOnly": True, "expires": -1},
            {"name": "PREF", "value": "hl=en", "domain": ".youtube.com", "path": "/", "secure": True, "httpOnly": False, "expires": -1},
        ],
        "origins": [],
    }
    p = tmp / "fake_state.json"
    p.write_text(json.dumps(state), encoding="utf-8")
    bm2 = BrowserManager(cfg.auto_install_browser)
    browser2 = await bm2.launch()
    t0 = time.time()
    res = await subs.subscribe_one(browser2, "https://www.youtube.com/@MrBeast", str(p), None, asyncio.Event())
    print(f"subscribe_one (fake cookie): {res} in {time.time() - t0:.1f}s")
    await browser2.close()
    await bm2.close()
    await bm.close()

    await db.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
