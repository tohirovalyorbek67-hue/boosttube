"""Ko'rish (views), watch time va live tomoshabin yuboruvchi engine."""
from __future__ import annotations

import asyncio
import logging
import random
import time
from contextlib import suppress

from playwright.async_api import Error as PlaywrightError, TimeoutError as PlaywrightTimeoutError

from .browser import STEALTH_JS, USER_AGENTS
from .proxy import ProxyPool

log = logging.getLogger(__name__)

BOT_CHECK_MARKERS = (
    "confirm you’re not a bot",
    "confirm you're not a bot",
    "confirm that you're not a bot",
    "sign in to confirm",
)

CONSENT_SELECTORS = (
    'button[aria-label*="Accept all"]',
    'button[aria-label*="Reject all"]',
    'button[aria-label*="Accept"]',
    'form[action*="consent"] button',
    'button:has-text("Accept all")',
    'button:has-text("Reject all")',
    'button:has-text("I agree")',
)

# video ni mute qilib ijro etishga urinadi, sifatni eng pastga tushiradi
JS_PLAY = """
() => {
  const v = document.querySelector('video');
  if (!v) return {found: false};
  try { v.muted = true; v.volume = 0; } catch (e) {}
  if (v.paused && !v.ended) {
    try { const p = v.play(); if (p && p.catch) p.catch(() => {}); } catch (e) {}
  }
  try {
    const mp = document.getElementById('movie_player');
    if (mp && mp.setPlaybackQualityRange) mp.setPlaybackQualityRange('144', '144');
  } catch (e) {}
  return {found: true, paused: !!v.paused, ended: !!v.ended, t: v.currentTime || 0, ready: v.readyState};
}
"""


async def _route_filter(route) -> None:
    """Rasm va shriftlarni bloklaydi — trafikni tejash uchun."""
    try:
        if route.request.resource_type in ("image", "font"):
            await route.abort()
        else:
            await route.continue_()
    except Exception:  # noqa: BLE001
        pass


async def handle_consent(page) -> None:
    """YouTube cookie/consent sahifasini o'tib yuborish."""
    try:
        if "consent." in (page.url or ""):
            for sel in CONSENT_SELECTORS:
                loc = page.locator(sel).first
                try:
                    if await loc.count() and await loc.is_visible():
                        await loc.click(timeout=2500)
                        await page.wait_for_timeout(1500)
                        return
                except Exception:  # noqa: BLE001
                    continue
    except Exception:  # noqa: BLE001
        pass


async def is_bot_check(page) -> bool:
    """YouTube 'Sign in to confirm you're not a bot' sahifasini ko'rsatdimi."""
    try:
        url = page.url or ""
        if "accounts.google.com" in url and ("signin" in url.lower() or "servicelogin" in url.lower()):
            return True
        text = await page.evaluate(
            "() => document.body ? document.body.innerText.slice(0, 3000) : ''"
        )
    except Exception:  # noqa: BLE001
        return False
    low = (text or "").lower()
    return any(m in low for m in BOT_CHECK_MARKERS)


async def _click_first(page, selectors) -> bool:
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if await loc.count() and await loc.is_visible():
                await loc.click(timeout=700)
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


async def ensure_playback(page, cancel: asyncio.Event) -> str:
    """Video ijro etilishini ta'minlaydi. 'playing' yoki xato sababi qaytaradi."""
    deadline = time.monotonic() + 25.0
    playing = False
    while time.monotonic() < deadline:
        if cancel.is_set():
            return "cancelled"
        try:
            st = await page.evaluate(JS_PLAY)
        except Exception:  # noqa: BLE001
            st = {}
            await asyncio.sleep(0.8)
            continue
        if st.get("found") and (st.get("t", 0) > 0.25 or st.get("ended")):
            playing = True
            break
        await _click_first(page, (".ytp-large-play-button", ".ytp-play-button", "button.ytp-play-button"))
        await asyncio.sleep(1.1)
    if not playing:
        return "no_play"
    # reklamalarni o'tkazish
    for _ in range(14):
        if cancel.is_set():
            return "cancelled"
        try:
            ad = await page.evaluate("() => !!document.querySelector('#movie_player.ad-showing')")
        except Exception:  # noqa: BLE001
            ad = False
        if not ad:
            break
        await _click_first(page, (
            ".ytp-skip-ad-button", ".ytp-ad-skip-button-modern",
            ".ytp-skip-button", ".ytp-ad-overlay-close-button",
        ))
        await asyncio.sleep(1.0)
    return "playing"


async def wait_watch(page, seconds: float, cancel: asyncio.Event, live: bool = False) -> str:
    """Belgilangan vaqt davomida tomosha qiladi (bekor qilishga sezgir)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + seconds
    chunk_idx = 0
    while True:
        if cancel.is_set():
            return "cancelled"
        remaining = deadline - loop.time()
        if remaining <= 0:
            return "ok"
        await asyncio.sleep(min(remaining, 5.0))
        chunk_idx += 1
        if live and chunk_idx % 3 == 0:
            # live oqim uzilib qolmasin — holatni tekshirib, ijroni davom ettiramiz
            try:
                st = await page.evaluate(JS_PLAY)
            except Exception:  # noqa: BLE001
                return "error"
            if st.get("found") and st.get("paused") and not st.get("ended"):
                await _click_first(page, (".ytp-play-button", ".ytp-large-play-button"))


async def attempt_view(browser, url: str, proxy, mode: str, seconds: float,
                      cancel: asyncio.Event, low_bandwidth: bool = True) -> str:
    """Bitta urinish. Natija: 'ok' yoki xato sababi."""
    context = None
    try:
        kwargs = {
            "user_agent": random.choice(USER_AGENTS),
            "locale": "en-US",
            "viewport": {"width": 480, "height": 360},
            "extra_http_headers": {"Accept-Language": "en-US,en;q=0.9"},
        }
        if proxy is not None:
            kwargs["proxy"] = proxy.playwright()
        context = await browser.new_context(**kwargs)
        await context.add_init_script(STEALTH_JS)
        if low_bandwidth:
            await context.route("**/*", _route_filter)
        page = await context.new_page()
        page.set_default_timeout(15000)
        await page.goto(url, wait_until="domcontentloaded", timeout=35000)
        await handle_consent(page)
        await page.wait_for_timeout(700)
        if await is_bot_check(page):
            return "bot_check"
        status = await ensure_playback(page, cancel)
        if status != "playing":
            return status
        res = await wait_watch(page, seconds, cancel, live=(mode == "live"))
        return res
    except PlaywrightTimeoutError:
        return "timeout"
    except PlaywrightError as e:
        msg = str(e).lower()
        if "proxy" in msg or "err_" in msg:
            return "proxy"
        return "error"
    except asyncio.CancelledError:
        return "cancelled"
    except Exception:  # noqa: BLE001
        log.debug("attempt_view xatosi", exc_info=True)
        return "error"
    finally:
        if context is not None:
            with suppress(Exception):
                await context.close()


async def run_view_job(job: dict, ctx, progress, cancel: asyncio.Event) -> dict:
    """Job: views | watch | live."""
    mode = job["type"]
    params = job.get("params") or {}
    count = max(1, int(params.get("count", 1)))
    if mode == "views":
        base_seconds = float(params.get("watch_seconds") or 45)
    else:
        base_seconds = float(params.get("minutes") or 10) * 60.0

    rows = await ctx.db.get_pool_proxies()
    pool = ProxyPool(rows, ctx.db)

    workers = int(params.get("workers") or ctx.cfg.max_workers)
    workers = max(1, min(workers, ctx.cfg.max_workers, count))
    if len(pool):
        workers = max(1, min(workers, len(pool)))
    progress.note(workers=workers, proxies=len(pool))

    browser = await ctx.browser.launch()
    lock = asyncio.Lock()
    state = {"next": 0}

    async def worker() -> None:
        while True:
            async with lock:
                if state["next"] >= count or cancel.is_set():
                    return
                state["next"] += 1
            proxy = pool.next()
            jitter = 1.0 if mode == "live" else random.uniform(0.92, 1.12)
            secs = max(5.0, base_seconds * jitter)
            reason = await attempt_view(
                browser, job["url"], proxy, mode, secs, cancel, low_bandwidth=ctx.cfg.low_bandwidth
            )
            await pool.report(proxy, reason)
            if reason == "cancelled":
                return
            await progress.record(reason)

    try:
        tasks = [asyncio.create_task(worker()) for _ in range(workers)]
        await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        with suppress(Exception):
            await browser.close()

    return {
        "ok": progress.ok,
        "failed": progress.failed,
        "workers": workers,
        "proxies": len(pool),
        "reasons": dict(progress.reasons),
    }
