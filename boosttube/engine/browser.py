"""Playwright Chromium brauzerini boshqarish (ishga tushirish, o'rnatish, yopish)."""
from __future__ import annotations

import asyncio
import logging
import sys

log = logging.getLogger(__name__)

CHROME_ARGS = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--disable-software-rasterizer",
    "--mute-audio",
    "--autoplay-policy=no-user-gesture-required",
    "--disable-blink-features=AutomationControlled",
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
    "--disable-features=TranslateUI,BackForwardCache,CalculateNativeWinOcclusion",
    "--window-size=480,360",
    "--js-flags=--max-old-space-size=192",
]

# navigator.webdriver izini yashirish
STEALTH_JS = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
if (!window.chrome) { window.chrome = { runtime: {} }; }
"""

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
]


class BrowserManager:
    def __init__(self, auto_install: bool = True):
        self._pw = None
        self._ready = False
        self._auto_install = auto_install
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        """Playwright drayverini ishga tushiradi (brauzer hali ochilmaydi)."""
        if self._pw is not None:
            return
        from playwright.async_api import async_playwright
        self._pw = await async_playwright().start()

    async def _try_launch(self):
        return await self._pw.chromium.launch(headless=True, args=CHROME_ARGS)

    async def ensure_ready(self) -> None:
        async with self._lock:
            if self._ready:
                return
            await self.start()
            try:
                b = await self._try_launch()
                await b.close()
                self._ready = True
                return
            except Exception as e:  # noqa: BLE001
                if not self._auto_install:
                    raise
                log.warning("Chromium topilmadi yoki ishga tushmadi (%s). O'rnatilmoqda...", e)
            await self._install()
            b = await self._try_launch()
            await b.close()
            self._ready = True

    async def _install(self) -> None:
        variants = (["install", "chromium", "--only-shell"], ["install", "chromium"])
        last = ""
        for extra in variants:
            log.info("playwright %s", " ".join(extra))
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "playwright", *extra,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            _, err = await proc.communicate()
            if proc.returncode == 0:
                return
            last = (err or b"").decode("utf-8", "ignore")[-500:]
        raise RuntimeError(f"Chromium o'rnatilmadi: {last}")

    async def launch(self):
        await self.ensure_ready()
        return await self._try_launch()

    async def close(self) -> None:
        if self._pw is not None:
            try:
                await self._pw.stop()
            except Exception:  # noqa: BLE001
                pass
            self._pw = None
            self._ready = False
