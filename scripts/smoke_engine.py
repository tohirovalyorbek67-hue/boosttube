"""Haqiqiy YouTube ga qarshi engine smoke testi (qo'lda ishga tushiriladi).

Ishlatish:
    python scripts/smoke_engine.py
    SMOKE_URL=https://www.youtube.com/live/... SMOKE_MODE=live SMOKE_SECONDS=20 python scripts/smoke_engine.py
"""
import asyncio
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from boosttube import texts  # noqa: E402
from boosttube.config import load_config  # noqa: E402
from boosttube.engine import views  # noqa: E402
from boosttube.engine.browser import BrowserManager  # noqa: E402

URL = os.getenv("SMOKE_URL", "https://www.youtube.com/watch?v=jNQXAC9IVRw")
MODE = os.getenv("SMOKE_MODE", "views")
SECONDS = float(os.getenv("SMOKE_SECONDS", "20"))
DIAG = os.getenv("SMOKE_DIAG", "1") == "1"


async def diagnose(browser, url: str) -> None:
    """YouTube sahifasida nima ko'rinayotganini qisqa qilib chiqaradi."""
    ctx = await browser.new_context(locale="en-US", viewport={"width": 480, "height": 360})
    page = await ctx.new_page()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=35000)
        await views.handle_consent(page)
        await page.wait_for_timeout(5000)
        print("--- DIAG ---")
        print("url:", page.url[:160])
        print("title:", (await page.title())[:120])
        bot = await views.is_bot_check(page)
        print("bot_check:", bot)
        st = await page.evaluate(views.JS_PLAY)
        print("video state:", st)
        try:
            body = await page.evaluate("() => document.body ? document.body.innerText.slice(0, 700) : ''")
            print("body:", " | ".join(line.strip() for line in (body or "").splitlines() if line.strip())[:500])
        except Exception as ex:  # noqa: BLE001
            print("body error:", ex)
        err = await page.evaluate(
            "() => { const e = document.querySelector('.ytp-error, yt-playability-error-supported-renderers');"
            " return e ? e.innerText.slice(0, 300) : ''; }"
        )
        if err:
            print("player error:", err.replace('\n', ' | ')[:300])
        shot = ROOT / "data" / "smoke.png"
        shot.parent.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(shot))
        print("screenshot:", shot)
        print("--- /DIAG ---")
    except Exception as ex:  # noqa: BLE001
        print("diag error:", type(ex).__name__, str(ex)[:200])
    finally:
        await ctx.close()


async def main() -> int:
    cfg = load_config()
    bm = BrowserManager(cfg.auto_install_browser)
    await bm.ensure_ready()
    browser = await bm.launch()
    cancel = asyncio.Event()
    try:
        t0 = time.time()
        res = await views.attempt_view(browser, URL, None, MODE, SECONDS, cancel, low_bandwidth=cfg.low_bandwidth)
        dt = time.time() - t0
        print(f"RESULT: {res} in {dt:.1f}s (url={URL}, mode={MODE}, watch={SECONDS}s)")
        if DIAG and res != "ok":
            await diagnose(browser, URL)
        return 0 if res == "ok" else 1
    finally:
        await browser.close()
        await bm.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
