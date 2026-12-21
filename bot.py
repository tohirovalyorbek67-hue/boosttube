"""BoostTube — ishga tushirish nuqtasi (polling yoki webhook)."""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from contextlib import suppress

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, CallbackQuery, Message

from boosttube import __version__, handlers
from boosttube.config import Config, load_config
from boosttube.db import Database
from boosttube.engine import EngineContext
from boosttube.engine.browser import BrowserManager
from boosttube.jobs import JobManager
from boosttube.smm import SMMClient

log = logging.getLogger("boosttube")

ALLOWED_COMMANDS = ("/start", "/id", "/help")


class AccessMiddleware(BaseMiddleware):
    """Faqat OWNER_ID dagi foydalanuvchilarga ruxsat beradi.

    Agar OWNER_ID (va DB dagi egasi) bo'sh bo'lsa, shaxsiy chatda botga birinchi
    bo'lib yozgan foydalanuvchi avtomatik egasi sifatida saqlanadi (ALLOW_CLAIM=1).
    """

    def __init__(self, owners, db=None, allow_claim: bool = True):
        self.base_owners = set(owners or ())
        self.db = db
        self.allow_claim = allow_claim
        self._claimed = None  # None — hali DB dan o'qilmadi, 0 — egasi yo'q
        self._lock = asyncio.Lock()

    async def _load(self) -> None:
        if self._claimed is None:
            oid = None
            if self.db is not None:
                with suppress(Exception):
                    oid = await self.db.get_owner_id()
            self._claimed = oid or 0

    def _owner_set(self) -> set:
        owners = set(self.base_owners)
        if self._claimed:
            owners.add(self._claimed)
        return owners

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user") or getattr(event, "from_user", None)
        uid = user.id if user is not None else None
        await self._load()
        owners = self._owner_set()
        if uid is not None and uid in owners:
            return await handler(event, data)

        if (
            uid is not None and not owners and self.allow_claim and self.db is not None
            and isinstance(event, Message) and getattr(event.chat, "type", "") == "private"
        ):
            text = (event.text or "").strip()
            cmd = text.split()[0].split("@")[0].lower() if text else ""
            if cmd == "/start":
                async with self._lock:
                    if self._claimed == 0 and not self.base_owners:
                        claimed = await self.db.claim_owner(uid)
                        self._claimed = claimed or 0
                        if claimed == uid:
                            log.warning(
                                "OWNER_ID bo'sh — birinchi foydalanuvchi (%s) bot egasi sifatida saqlandi",
                                uid,
                            )
                            data["just_claimed"] = True
                            return await handler(event, data)
                if uid in self._owner_set():
                    return await handler(event, data)

        if isinstance(event, Message):
            text = (event.text or "").strip()
            cmd = text.split()[0].split("@")[0].lower() if text else ""
            if cmd in ALLOWED_COMMANDS or cmd == "/cancel":
                with suppress(Exception):
                    await event.answer(
                        "⛔️ <b>Ruxsat yo'q</b>\n\n"
                        f"Sizning Telegram ID: <code>{uid if uid is not None else '?'}</code>\n"
                        "Bot egasi shu ID ni <code>OWNER_ID</code> sozlamasiga qo'shishi kerak."
                    )
            return None
        if isinstance(event, CallbackQuery):
            with suppress(Exception):
                await event.answer("⛔️ Ruxsat yo'q", show_alert=False)
            return None
        return None


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)
    logging.getLogger("aiogram.dispatcher.event.bases").setLevel(logging.ERROR)


def build_dispatcher(cfg: Config, db: Database, browser: BrowserManager, smm):
    bot = Bot(
        cfg.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )
    dp = Dispatcher(storage=MemoryStorage())
    ctx = EngineContext(browser=browser, db=db, cfg=cfg)
    mgr = JobManager(db=db, ctx=ctx, bot=bot)
    dp["db"] = db
    dp["cfg"] = cfg
    dp["mgr"] = mgr
    dp["smm"] = smm
    dp["browser"] = browser

    access = AccessMiddleware(cfg.owner_ids, db=db, allow_claim=cfg.allow_claim)
    dp.message.outer_middleware(access)
    dp.callback_query.outer_middleware(access)
    # Router modul darajasida bitta bo'lgani uchun, agar u avval boshqa Dispatcher ga
    # ulangan bo'lsa (masalan testlarda), avval uzib olamiz.
    router = handlers.router
    if getattr(router, "_parent_router", None) is not None:
        old_parent = router._parent_router
        with suppress(ValueError):
            old_parent.sub_routers.remove(router)
        router._parent_router = None
    dp.include_router(router)

    async def on_startup() -> None:
        mgr.start()

        async def warmup() -> None:
            try:
                await browser.ensure_ready()
                log.info("Brauzer tayyor (Chromium ishga tushdi)")
            except Exception:  # noqa: BLE001
                log.exception("Brauzerni oldindan tayyorlab bo'lmadi — birinchi vazifada qayta urinamiz")

        asyncio.create_task(warmup())

    async def on_shutdown() -> None:
        with suppress(asyncio.CancelledError, Exception):
            await mgr.stop()
        with suppress(asyncio.CancelledError, Exception):
            await browser.close()
        with suppress(asyncio.CancelledError, Exception):
            await db.close()

    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)
    return bot, dp, mgr


async def run_polling(cfg: Config, bot: Bot, dp: Dispatcher) -> None:
    # Agar webhook o'rnatilgan bo'lsa (masalan, Render'dagi nusxa ishlayotgan bo'lsa),
    # polling uni o'chirib yubormasligi kerak — aks holda production nusxa jim qoladi.
    info = await bot.get_webhook_info()
    if info.url:
        if not cfg.force_polling:
            log.error(
                "Webhook o'rnatilgan: %s — polling rejimi u bilan birga ishlamaydi. "
                "Agar bu eski webhook bo'lsa, FORCE_POLLING=1 qilib qayta ishga tushiring.",
                info.url,
            )
            raise SystemExit(1)
        log.warning("FORCE_POLLING=1 — eski webhook o'chirilmoqda: %s", info.url)
        await bot.delete_webhook(drop_pending_updates=False)
    await bot.set_my_commands([
        BotCommand(command="start", description="Menyu"),
        BotCommand(command="menu", description="Asosiy menyu"),
        BotCommand(command="cancel", description="Bekor qilish"),
        BotCommand(command="id", description="Telegram ID"),
    ])
    log.info("Polling rejimida ishlayapti…")
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


async def run_webhook(cfg: Config, bot: Bot, dp: Dispatcher) -> None:
    from aiohttp import web
    from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

    async def health(_request):
        return web.Response(text="BoostTube OK")

    app = web.Application()
    SimpleRequestHandler(
        dispatcher=dp, bot=bot, secret_token=cfg.webhook_secret or None
    ).register(app, path="/webhook")
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    setup_application(app, dp, bot=bot)

    # 1) Avval HTTP serverni ishga tushiramiz — port birinchi o'chadi,
    #    health check tez o'tadi (Telegram API sekin javob bersa ham).
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", cfg.port)
    await site.start()
    log.info("HTTP server ishga tushdi (port %s)", cfg.port)

    # 2) Webhookni fon rejimida o'rnatamiz (retry bilan, serverni kutib qoldirmaydi)
    async def _set_webhook() -> None:
        for attempt in range(1, 6):
            try:
                await bot.set_webhook(
                    url=f"{cfg.public_url}/webhook",
                    secret_token=cfg.webhook_secret or None,
                    allowed_updates=dp.resolve_used_update_types(),
                    drop_pending_updates=False,
                )
                log.info("Webhook o'rnatildi: %s/webhook", cfg.public_url)
                return
            except Exception as e:  # noqa: BLE001
                log.warning("set_webhook urinish %s/5 xato: %s", attempt, e)
                await asyncio.sleep(3)
        log.error("Webhookni o'rnatib bo'lmadi — loglarni tekshiring")

    asyncio.create_task(_set_webhook())

    try:
        await asyncio.Event().wait()
    finally:
        with suppress(Exception):
            await runner.cleanup()


async def run_bot(cfg: Config) -> None:
    log.info(
        "BoostTube ishga tushmoqda… | webhook=%s | port=%s | data_dir=%s",
        bool(cfg.public_url), cfg.port, cfg.data_dir,
    )
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(cfg.data_dir / "boosttube.db")
    await db.init()
    interrupted = await db.mark_interrupted_jobs()
    if interrupted:
        log.warning("%s ta tugallanmagan vazifa 'xato' deb belgilandi", interrupted)

    browser = BrowserManager(cfg.auto_install_browser)
    await browser.start()
    smm = SMMClient(cfg.smm_api_url, cfg.smm_api_key) if cfg.smm_enabled else None
    bot, dp, _mgr = build_dispatcher(cfg, db, browser, smm)
    # get_me — faqat log uchun; Telegram API sekin javob bersa bloklamasligi kerak
    with suppress(Exception):
        me = await asyncio.wait_for(bot.get_me(), timeout=25)
        log.info("BoostTube v%s | bot: @%s | ownerlar: %s", __version__, me.username, sorted(cfg.owner_ids) or "YO'Q!")
    if not cfg.owner_ids:
        if cfg.allow_claim:
            log.warning(
                "OWNER_ID ko'rsatilmagan — botga shaxsiy chatda birinchi bo'lib /start yozgan foydalanuvchi egasi bo'ladi!"
            )
        else:
            log.warning("OWNER_ID ko'rsatilmagan! Botga /start yozib, o'z ID ingizni bilib OWNER_ID ga qo'shing.")
    try:
        if cfg.public_url:
            await run_webhook(cfg, bot, dp)
        else:
            await run_polling(cfg, bot, dp)
    finally:
        with suppress(Exception):
            await bot.session.close()


async def self_test(cfg: Config) -> int:
    """Telegramsiz diagnostika: DB, brauzer, YouTube tahlil."""
    print(f"BoostTube v{__version__} self-test")
    print("owner_ids:", sorted(cfg.owner_ids) or "YO'Q (botga /start yozib ID oling)")
    print("max_workers:", cfg.max_workers, "| data_dir:", cfg.data_dir)
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(cfg.data_dir / "selftest.db")
    await db.init()
    print("db: OK")
    await db.close()
    browser = BrowserManager(cfg.auto_install_browser)
    t0 = time.time()
    await browser.ensure_ready()
    b = await browser.launch()
    page = await b.new_page()
    await page.set_content("<h1>BoostTube OK</h1>")
    txt = await page.inner_text("h1")
    await b.close()
    await browser.close()
    print(f"browser: {txt} ({time.time() - t0:.1f}s)")
    return 0


def parse_args():
    p = argparse.ArgumentParser(description="BoostTube Telegram bot")
    p.add_argument("--self-test", action="store_true", help="Telegramsiz diagnostika")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    cfg = load_config()
    setup_logging(cfg.log_level)
    if args.self_test:
        sys.exit(asyncio.run(self_test(cfg)))
    try:
        asyncio.run(run_bot(cfg))
    except (KeyboardInterrupt, SystemExit):
        pass


if __name__ == "__main__":
    main()
