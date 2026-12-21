"""Obunachi (subscribers) engine: YouTube akkaunt cookie'lari orqali kanalga obuna bo'lish."""
from __future__ import annotations

import asyncio
import logging
import random
import time
from contextlib import suppress

from playwright.async_api import Error as PlaywrightError, TimeoutError as PlaywrightTimeoutError

from .browser import STEALTH_JS, USER_AGENTS
from .proxy import ProxyPool
from .views import handle_consent, is_bot_check

log = logging.getLogger(__name__)

SUB_BUTTON_SELECTORS = (
    "#subscribe-button button",
    "ytd-subscribe-button-renderer button",
    "yt-subscribe-button-view-model button",
)
AVATAR_SELECTORS = (
    "button#avatar-btn",
    "ytd-topbar-menu-button-renderer #avatar-btn",
    "#avatar-btn",
)
SIGNIN_SELECTORS = (
    'ytd-topbar-menu-button-renderer a[href*="ServiceLogin"]',
    'a[href*="accounts.google.com/ServiceLogin"]',
    'tp-yt-paper-button[aria-label*="Sign in"]',
)
# Proksi aybdor bo'lgan sabablar
PROXY_REASONS = {"ok", "bot_check", "timeout", "proxy"}


def _is_subscribed_text(text: str) -> bool:
    low = (text or "").strip().lower()
    return "subscribed" in low or "obuna" in low


async def subscribe_one(browser, channel_url: str, storage_state_path: str, proxy,
                        cancel: asyncio.Event) -> str:
    """Bitta akkaunt bilan kanalga obuna bo'ladi. 'ok' yoki sabab."""
    context = None
    try:
        kwargs = {
            "user_agent": random.choice(USER_AGENTS),
            "locale": "en-US",
            "viewport": {"width": 1280, "height": 720},
            "extra_http_headers": {"Accept-Language": "en-US,en;q=0.9"},
        }
        if proxy is not None:
            kwargs["proxy"] = proxy.playwright()
        context = await browser.new_context(storage_state=storage_state_path, **kwargs)
        await context.add_init_script(STEALTH_JS)
        page = await context.new_page()
        page.set_default_timeout(15000)
        await page.goto(channel_url, wait_until="domcontentloaded", timeout=35000)
        await handle_consent(page)
        await page.wait_for_timeout(1500)
        if cancel.is_set():
            return "cancelled"
        if await is_bot_check(page):
            return "bot_check"

        # login holati: avatar (kirgan) yoki "Sign in" (kirmagan) paydo bo'lishini kutamiz
        logged_in = False
        saw_signin = False
        login_deadline = time.monotonic() + 10.0
        while time.monotonic() < login_deadline:
            if cancel.is_set():
                return "cancelled"
            for sel in AVATAR_SELECTORS:
                try:
                    if await page.locator(sel).first.is_visible():
                        logged_in = True
                        break
                except Exception:  # noqa: BLE001
                    continue
            if logged_in:
                break
            for sel in SIGNIN_SELECTORS:
                try:
                    if await page.locator(sel).first.is_visible():
                        saw_signin = True
                        break
                except Exception:  # noqa: BLE001
                    continue
            if saw_signin:
                break
            await asyncio.sleep(0.4)
        if not logged_in:
            # faqat aniq "Sign in" ko'rinsa akkauntni invalid qilamiz
            return "login" if saw_signin else "no_button"

        # obuna tugmasi
        btn = None
        for sel in SUB_BUTTON_SELECTORS:
            loc = page.locator(sel).first
            try:
                await loc.wait_for(state="visible", timeout=9000)
                btn = loc
                break
            except Exception:  # noqa: BLE001
                continue
        if btn is None:
            return "no_button"

        text = await btn.inner_text()
        if _is_subscribed_text(text):
            return "ok"

        await btn.click(timeout=5000)
        await page.wait_for_timeout(2500)
        if cancel.is_set():
            return "cancelled"
        try:
            text = await btn.inner_text()
        except Exception:  # noqa: BLE001
            text = ""
        if _is_subscribed_text(text):
            return "ok"
        try:
            body = (await page.evaluate("() => document.body ? document.body.innerText.slice(0, 2500) : ''")).lower()
        except Exception:  # noqa: BLE001
            body = ""
        if "sign in" in body and ("subscribe" in body or "obuna" in body):
            return "login"
        return "no_button"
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
        log.debug("subscribe_one xatosi", exc_info=True)
        return "error"
    finally:
        if context is not None:
            with suppress(Exception):
                await context.close()


async def run_subs_job(job: dict, ctx, progress, cancel: asyncio.Event) -> dict:
    params = job.get("params") or {}
    channel_url = job["url"]
    channel_key = job.get("target") or channel_url

    accounts = await ctx.db.list_accounts(active_only=True)
    seen = await ctx.db.subs_seen(channel_key)
    candidates = [a for a in accounts if a["id"] not in seen]

    requested = int(params.get("count") or len(candidates))
    candidates = candidates[:max(0, requested)]

    rows = await ctx.db.get_pool_proxies()
    pool = ProxyPool(rows, ctx.db)

    workers = int(params.get("workers") or 1)
    workers = max(1, min(workers, ctx.cfg.max_workers, len(candidates) or 1))
    progress.note(workers=workers, proxies=len(pool))

    if not candidates:
        await progress.record("no_accounts")
        return {"ok": 0, "failed": 0, "reasons": {"no_accounts": 1}, "workers": 0, "proxies": len(pool)}

    browser = await ctx.browser.launch()
    lock = asyncio.Lock()
    state = {"next": 0}

    async def worker() -> None:
        while True:
            async with lock:
                if state["next"] >= len(candidates) or cancel.is_set():
                    return
                acc = candidates[state["next"]]
                state["next"] += 1
            proxy = pool.next()
            reason = await subscribe_one(browser, channel_url, acc["file"], proxy, cancel)
            if reason == "cancelled":
                return
            if reason in PROXY_REASONS:
                await pool.report(proxy, reason)
            if reason == "ok":
                await ctx.db.add_subs_log(acc["id"], channel_key)
                await ctx.db.mark_account_used(acc["id"], "active")
            elif reason == "login":
                await ctx.db.mark_account_used(acc["id"], "invalid")
            else:
                await ctx.db.mark_account_used(acc["id"])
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
