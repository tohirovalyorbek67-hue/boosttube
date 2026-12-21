"""Telegram bot handlerlari (aiogram 3)."""
from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from contextlib import suppress
from pathlib import Path

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, LinkPreviewOptions, Message

from . import cookies as cookie_utils
from . import keyboards as kb
from . import texts as T
from . import yt
from .engine.proxy import parse_many, row_to_proxy, test_proxy
from .smm import SMMError

log = logging.getLogger(__name__)
router = Router(name="main")

WATCH_OPTIONS = (30, 45, 60, 90, 120)


class S(StatesGroup):
    link = State()          # havola kutilmoqda (flow: views/watch/live)
    choose = State()        # tugma tanlanishi kutilmoqda
    custom = State()        # qo'lda son kiritish
    proxy_add = State()     # proksi ro'yxati
    subs_link = State()     # kanal havolasi
    subs_add = State()      # cookie fayli
    smm_search = State()
    smm_service = State()
    smm_link = State()
    smm_qty = State()
    smm_order = State()


# --------------------------------------------------------------------- helpers
async def edit(message: Message, text: str, reply_markup=None) -> None:
    if message is None:
        return
    try:
        await message.edit_text(
            text, reply_markup=reply_markup,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
    except TelegramBadRequest as ex:
        if "not modified" not in str(ex).lower():
            log.debug("edit xatosi: %s", ex)
    except Exception:  # noqa: BLE001
        log.debug("edit xatosi", exc_info=True)


async def get_workers(db, cfg) -> int:
    raw = await db.get_setting("workers", str(cfg.max_workers))
    try:
        n = int(raw)
    except (TypeError, ValueError):
        n = cfg.max_workers
    return max(1, min(n, cfg.max_workers))


async def get_watch(db, cfg) -> int:
    raw = await db.get_setting("watch_seconds", str(cfg.default_watch_seconds))
    try:
        n = int(raw)
    except (TypeError, ValueError):
        n = cfg.default_watch_seconds
    return max(10, n)


async def menu_parts(db, cfg, smm):
    counts = await db.proxy_counts()
    acc = await db.count_accounts()
    text = T.menu_text(counts, acc, await get_watch(db, cfg), await get_workers(db, cfg), smm is not None)
    return text, kb.main_menu(smm is not None)


# ------------------------------------------------------------------ start / nav
@router.message(CommandStart())
async def cmd_start(msg: Message, state: FSMContext, db, cfg, smm, just_claimed: bool = False):
    await state.clear()
    text, menu = await menu_parts(db, cfg, smm)
    name = T.e(msg.from_user.first_name or "do'st")
    extra = ""
    if just_claimed:
        extra = (
            "\n\n👑 <b>Siz bot egasi sifatida qayd etildingiz!</b>\n"
            f"🆔 Sizning ID: <code>{msg.from_user.id}</code>\n"
            "<i>Bu ID ni <code>OWNER_ID</code> sozlamasiga yozib qo'ysangiz, bot qayta ishga tushganda ham egasi saqlanadi.</i>"
        )
    await msg.answer(f"👋 Salom, <b>{name}</b>!\n\n{text}{extra}", reply_markup=menu)


@router.message(Command("menu"))
async def cmd_menu(msg: Message, state: FSMContext, db, cfg, smm):
    await state.clear()
    text, menu = await menu_parts(db, cfg, smm)
    await msg.answer(text, reply_markup=menu)


@router.message(Command("id"))
async def cmd_id(msg: Message):
    await msg.answer(f"🆔 Sizning Telegram ID: <code>{msg.from_user.id}</code>")


@router.message(Command("cancel"))
async def cmd_cancel(msg: Message, state: FSMContext, db, cfg, smm):
    await state.clear()
    text, menu = await menu_parts(db, cfg, smm)
    await msg.answer("❌ Bekor qilindi.\n\n" + text, reply_markup=menu)


@router.callback_query(F.data == "nav:menu")
async def nav_menu(cb: CallbackQuery, state: FSMContext, db, cfg, smm):
    await cb.answer()
    await state.clear()
    text, menu = await menu_parts(db, cfg, smm)
    await edit(cb.message, text, menu)


@router.callback_query(F.data == "nav:cancel")
async def nav_cancel(cb: CallbackQuery, state: FSMContext, db, cfg, smm):
    await cb.answer("Bekor qilindi")
    await state.clear()
    text, menu = await menu_parts(db, cfg, smm)
    await edit(cb.message, "❌ Bekor qilindi.\n\n" + text, menu)


@router.callback_query(F.data == "m:help")
async def open_help(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.clear()
    await edit(cb.message, T.HELP_TEXT, kb.back())


# ------------------------------------------------------------- link -> options
@router.callback_query(F.data == "m:views")
async def open_views(cb: CallbackQuery, state: FSMContext, db):
    await cb.answer()
    counts = await db.proxy_counts()
    await state.set_state(S.link)
    await state.set_data({"flow": "views"})
    await edit(cb.message, T.VIEWS_PROMPT + T.no_proxy_warning(counts), kb.back())


@router.callback_query(F.data == "m:watch")
async def open_watch(cb: CallbackQuery, state: FSMContext, db):
    await cb.answer()
    counts = await db.proxy_counts()
    await state.set_state(S.link)
    await state.set_data({"flow": "watch"})
    await edit(cb.message, T.WATCH_PROMPT + T.no_proxy_warning(counts), kb.back())


@router.callback_query(F.data == "m:live")
async def open_live(cb: CallbackQuery, state: FSMContext, db):
    await cb.answer()
    counts = await db.proxy_counts()
    await state.set_state(S.link)
    await state.set_data({"flow": "live"})
    await edit(cb.message, T.LIVE_PROMPT + T.no_proxy_warning(counts), kb.back())


@router.message(S.link)
async def on_link(msg: Message, state: FSMContext, cfg):
    data = await state.get_data()
    flow = data.get("flow", "views")
    parsed = yt.parse_youtube(msg.text or "")
    if not parsed:
        await msg.answer("❌ Bu YouTube havolasiga o'xshamadi. Qaytadan yuboring yoki /cancel:")
        return
    if parsed["kind"] == "channel":
        await msg.answer("❌ Bu kanal havolasi. Video havolasini yuboring yoki /cancel:")
        return
    title = ""
    t, _author = await yt.fetch_video_info(parsed["url"])
    if t:
        title = t
    await state.set_data({
        "flow": flow, "vid": parsed["id"], "kind": parsed["kind"],
        "url": parsed["url"], "title": title,
    })
    await state.set_state(S.choose)
    head = f"🎬 <b>{T.e(title) if title else 'YouTube video'}</b>\n🔗 {T.e(parsed['url'])}\n\n"
    if flow == "views":
        await msg.answer(
            head + f"🔢 Nechta ko'rish yuboramiz? (maks. {cfg.max_views_per_job})",
            reply_markup=kb.options("v:c:", [10, 25, 50, 100], custom_label="✍️ Boshqa son", back_to="m:views"),
        )
    elif flow == "watch":
        await msg.answer(
            head + "🔢 Nechta sessiya (tomosha) bo'lsin?",
            reply_markup=kb.options("w:s:", [1, 3, 5, 10], custom_label="✍️ Boshqa son", back_to="m:watch"),
        )
    else:
        await msg.answer(
            head + "🔢 Nechta live tomoshabin yuboramiz?",
            reply_markup=kb.options("l:v:", [5, 10, 25, 50], custom_label="✍️ Boshqa son", back_to="m:live"),
        )


# ---------------------------------------------------------------- views flow
async def start_views(target: Message, state: FSMContext, db, cfg, mgr, count: int,
                      user_id: int, chat_id: int) -> None:
    data = await state.get_data()
    await state.clear()
    jid = await mgr.submit(
        type_="views", user_id=user_id, chat_id=chat_id,
        url=data["url"], title=data.get("title", ""), target=data.get("vid", ""),
        params={"count": int(count), "workers": await get_workers(db, cfg), "watch_seconds": await get_watch(db, cfg)},
    )
    await edit(target, f"✅ Vazifa <b>#{jid}</b> navbatga qo'yildi.", kb.cancel_job(jid))


@router.callback_query(F.data.startswith("v:c:"))
async def views_count(cb: CallbackQuery, state: FSMContext, db, cfg, mgr):
    await cb.answer()
    val = cb.data.split(":")[2]
    data = await state.get_data()
    if not data.get("url"):
        await edit(cb.message, "⚠️ Havola yo'qolgan. Qaytadan boshlang.", kb.back())
        return
    if val == "custom":
        await state.set_state(S.custom)
        await state.update_data(stage="views_count")
        await edit(cb.message, f"✍️ Nechta ko'rish? Butun son yuboring (1–{cfg.max_views_per_job}):", kb.back("m:views"))
        return
    await start_views(cb.message, state, db, cfg, mgr, int(val), cb.from_user.id, cb.message.chat.id)


# ----------------------------------------------------------------- watch flow
def _watch_minutes_text(data: dict) -> str:
    title = data.get("title") or ""
    head = f"🎬 <b>{T.e(title) if title else 'YouTube video'}</b>\n🔗 {T.e(data.get('url', ''))}\n\n"
    return head + f"⏱ {data.get('sessions')} ta sessiya — har biri necha daqiqa tomosha qilsin?"


async def start_watch(target: Message, state: FSMContext, db, cfg, mgr, sessions: int, minutes: int,
                      user_id: int, chat_id: int) -> None:
    data = await state.get_data()
    await state.clear()
    jid = await mgr.submit(
        type_="watch", user_id=user_id, chat_id=chat_id,
        url=data["url"], title=data.get("title", ""), target=data.get("vid", ""),
        params={"count": int(sessions), "minutes": int(minutes), "workers": await get_workers(db, cfg)},
    )
    await edit(target, f"✅ Vazifa <b>#{jid}</b> navbatga qo'yildi.", kb.cancel_job(jid))


@router.callback_query(F.data.startswith("w:s:"))
async def watch_sessions(cb: CallbackQuery, state: FSMContext, db, cfg):
    await cb.answer()
    val = cb.data.split(":")[2]
    data = await state.get_data()
    if not data.get("url"):
        await edit(cb.message, "⚠️ Havola yo'qolgan. Qaytadan boshlang.", kb.back())
        return
    if val == "custom":
        await state.set_state(S.custom)
        await state.update_data(stage="watch_sessions")
        await edit(cb.message, "✍️ Nechta sessiya? Butun son yuboring (1–50):", kb.back("m:watch"))
        return
    await state.update_data(sessions=int(val))
    await edit(cb.message, _watch_minutes_text({**data, "sessions": int(val)}),
               kb.options("w:m:", [5, 10, 30, 60], custom_label="✍️ Boshqa daqiqa", back_to="m:watch"))


@router.callback_query(F.data.startswith("w:m:"))
async def watch_minutes(cb: CallbackQuery, state: FSMContext, db, cfg, mgr):
    await cb.answer()
    val = cb.data.split(":")[2]
    data = await state.get_data()
    if not data.get("url") or not data.get("sessions"):
        await edit(cb.message, "⚠️ Ma'lumot yo'qolgan. Qaytadan boshlang.", kb.back())
        return
    if val == "custom":
        await state.set_state(S.custom)
        await state.update_data(stage="watch_minutes")
        await edit(cb.message, "✍️ Necha daqiqa? Butun son yuboring (1–240):", kb.back("m:watch"))
        return
    await start_watch(cb.message, state, db, cfg, mgr, data["sessions"], int(val), cb.from_user.id, cb.message.chat.id)


# ------------------------------------------------------------------ live flow
def _live_minutes_text(data: dict) -> str:
    title = data.get("title") or ""
    head = f"🎬 <b>{T.e(title) if title else 'YouTube live'}</b>\n🔗 {T.e(data.get('url', ''))}\n\n"
    return head + f"🔴 {data.get('viewers')} ta tomoshabin — necha daqiqa ushlab turamiz?"


async def start_live(target: Message, state: FSMContext, db, cfg, mgr, viewers: int, minutes: int,
                     user_id: int, chat_id: int) -> None:
    data = await state.get_data()
    await state.clear()
    jid = await mgr.submit(
        type_="live", user_id=user_id, chat_id=chat_id,
        url=data["url"], title=data.get("title", ""), target=data.get("vid", ""),
        params={"count": int(viewers), "minutes": int(minutes), "workers": await get_workers(db, cfg)},
    )
    await edit(target, f"✅ Vazifa <b>#{jid}</b> navbatga qo'yildi.", kb.cancel_job(jid))


@router.callback_query(F.data.startswith("l:v:"))
async def live_viewers(cb: CallbackQuery, state: FSMContext, db, cfg):
    await cb.answer()
    val = cb.data.split(":")[2]
    data = await state.get_data()
    if not data.get("url"):
        await edit(cb.message, "⚠️ Havola yo'qolgan. Qaytadan boshlang.", kb.back())
        return
    if val == "custom":
        await state.set_state(S.custom)
        await state.update_data(stage="live_viewers")
        await edit(cb.message, f"✍️ Nechta tomoshabin? Butun son yuboring (1–{cfg.max_views_per_job}):", kb.back("m:live"))
        return
    await state.update_data(viewers=int(val))
    await edit(cb.message, _live_minutes_text({**data, "viewers": int(val)}),
               kb.options("l:m:", [10, 30, 60], custom_label="✍️ Boshqa daqiqa", back_to="m:live"))


@router.callback_query(F.data.startswith("l:m:"))
async def live_minutes(cb: CallbackQuery, state: FSMContext, db, cfg, mgr):
    await cb.answer()
    val = cb.data.split(":")[2]
    data = await state.get_data()
    if not data.get("url") or not data.get("viewers"):
        await edit(cb.message, "⚠️ Ma'lumot yo'qolgan. Qaytadan boshlang.", kb.back())
        return
    if val == "custom":
        await state.set_state(S.custom)
        await state.update_data(stage="live_minutes")
        await edit(cb.message, "✍️ Necha daqiqa? Butun son yuboring (1–720):", kb.back("m:live"))
        return
    await start_live(cb.message, state, db, cfg, mgr, data["viewers"], int(val), cb.from_user.id, cb.message.chat.id)


# --------------------------------------------------------------- custom number
@router.message(S.custom)
async def custom_number(msg: Message, state: FSMContext, db, cfg, mgr):
    data = await state.get_data()
    stage = data.get("stage")
    text = (msg.text or "").strip()
    if not text.isdigit():
        await msg.answer("❌ Butun son kiriting yoki /cancel:")
        return
    n = int(text)

    if stage == "views_count":
        if not (1 <= n <= cfg.max_views_per_job):
            await msg.answer(f"❌ 1 dan {cfg.max_views_per_job} gacha son kiriting:")
            return
        await start_views(msg, state, db, cfg, mgr, n, msg.from_user.id, msg.chat.id)

    elif stage == "watch_sessions":
        if not (1 <= n <= 50):
            await msg.answer("❌ 1 dan 50 gacha son kiriting:")
            return
        await state.update_data(sessions=n)
        await state.set_state(S.choose)
        await msg.answer(_watch_minutes_text({**data, "sessions": n}),
                         reply_markup=kb.options("w:m:", [5, 10, 30, 60], custom_label="✍️ Boshqa daqiqa", back_to="m:watch"))

    elif stage == "watch_minutes":
        if not (1 <= n <= 240):
            await msg.answer("❌ 1 dan 240 gacha daqiqa kiriting:")
            return
        await start_watch(msg, state, db, cfg, mgr, data["sessions"], n, msg.from_user.id, msg.chat.id)

    elif stage == "live_viewers":
        if not (1 <= n <= cfg.max_views_per_job):
            await msg.answer(f"❌ 1 dan {cfg.max_views_per_job} gacha son kiriting:")
            return
        await state.update_data(viewers=n)
        await state.set_state(S.choose)
        await msg.answer(_live_minutes_text({**data, "viewers": n}),
                         reply_markup=kb.options("l:m:", [10, 30, 60], custom_label="✍️ Boshqa daqiqa", back_to="m:live"))

    elif stage == "live_minutes":
        if not (1 <= n <= 720):
            await msg.answer("❌ 1 dan 720 gacha daqiqa kiriting:")
            return
        await start_live(msg, state, db, cfg, mgr, data["viewers"], n, msg.from_user.id, msg.chat.id)

    else:
        await state.clear()
        await msg.answer("ℹ️ Holat eskirgan. /menu orqali qaytadan boshlang.")


@router.message(S.choose)
async def choose_fallback(msg: Message):
    await msg.answer("ℹ️ Iltimos, yuqoridagi tugmalardan birini tanlang yoki /cancel yuboring.")


# -------------------------------------------------------------------- proxies
@router.callback_query(F.data == "m:proxies")
async def open_proxies(cb: CallbackQuery, state: FSMContext, db):
    await cb.answer()
    await state.clear()
    counts = await db.proxy_counts()
    await edit(cb.message, T.proxies_text(counts), kb.proxies_menu())


@router.callback_query(F.data == "px:add")
async def px_add(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.set_state(S.proxy_add)
    await edit(cb.message, T.PROXY_ADD_PROMPT, kb.back("m:proxies"))


@router.message(S.proxy_add)
async def px_add_text(msg: Message, state: FSMContext, db):
    if not msg.text:
        await msg.answer("❌ Proksilarni matn ko'rinishida yuboring yoki /cancel:")
        return
    proxies, bad = parse_many(msg.text)
    if not proxies:
        await msg.answer("❌ Hech qanday proksi topilmadi. Formatni tekshirib qayta yuboring yoki /cancel:")
        return
    added, skipped = await db.add_proxies([p.to_dict() for p in proxies])
    await state.clear()
    counts = await db.proxy_counts()
    text = f"✅ <b>{added}</b> ta proksi qo'shildi."
    if skipped:
        text += f"\n♻️ Takroriy (allaqachon bor): <b>{skipped}</b>"
    if bad:
        text += f"\n⚠️ Xato qatorlar: <b>{len(bad)}</b>"
    text += "\n\n" + T.proxies_text(counts)
    await msg.answer(text, reply_markup=kb.after_add_kb())


@router.callback_query(F.data == "px:test")
async def px_test(cb: CallbackQuery, db, cfg):
    proxies = await db.list_proxies()
    if not proxies:
        await cb.answer("Proksilar yo'q. Avval qo'shing.", show_alert=True)
        return
    await cb.answer()
    msg = cb.message
    total = len(proxies)
    sem = asyncio.Semaphore(cfg.proxy_test_concurrency)
    stats = {"done": 0, "ok": 0, "fail": 0, "lat": []}
    lock = asyncio.Lock()
    last_edit = [0.0]
    await edit(msg, f"🔍 Tekshirilmoqda: 0/{total}…")

    async def one(row: dict) -> None:
        async with sem:
            res = await test_proxy(row_to_proxy(row))
        await db.set_proxy_test(row["id"], bool(res.get("ok")), res.get("latency_ms"), res.get("ip"))
        async with lock:
            stats["done"] += 1
            if res.get("ok"):
                stats["ok"] += 1
                stats["lat"].append(int(res.get("latency_ms") or 0))
            else:
                stats["fail"] += 1
            now = time.monotonic()
            if stats["done"] < total and now - last_edit[0] >= 2.5:
                last_edit[0] = now
                await edit(msg, f"🔍 Tekshirilmoqda: {stats['done']}/{total}  (✅ {stats['ok']}  ❌ {stats['fail']})")

    await asyncio.gather(*[one(r) for r in proxies], return_exceptions=True)
    avg = int(sum(stats["lat"]) / len(stats["lat"])) if stats["lat"] else 0
    text = (
        "🔍 <b>Proksilar tekshiruvi tugadi</b>\n\n"
        f"✅ Ishlaydi: <b>{stats['ok']}</b>\n"
        f"❌ O'lik: <b>{stats['fail']}</b>\n"
        f"⚡ O'rtacha kechikish: <b>{avg} ms</b>"
    )
    await edit(msg, text, kb.after_test_kb())


@router.callback_query(F.data == "px:reset")
async def px_reset(cb: CallbackQuery, db):
    await cb.answer()
    n = await db.reset_dead_proxies()
    counts = await db.proxy_counts()
    await edit(cb.message, f"♻️ <b>{n}</b> ta o'lik proksi qayta tekshirishga qaytarildi.\n\n" + T.proxies_text(counts),
               kb.proxies_menu())


@router.callback_query(F.data == "px:clean")
async def px_clean(cb: CallbackQuery, db):
    await cb.answer()
    n = await db.delete_dead_proxies()
    counts = await db.proxy_counts()
    await edit(cb.message, f"🧹 <b>{n}</b> ta o'lik proksi o'chirildi.\n\n" + T.proxies_text(counts), kb.proxies_menu())


@router.callback_query(F.data == "px:clear")
async def px_clear(cb: CallbackQuery):
    await cb.answer()
    await edit(cb.message, "🗑 <b>Hamma proksilarni o'chirasizmi?</b>\n\nBu amalni qaytarib bo'lmaydi.",
               kb.kb([[("🗑 Ha, hammasini o'chirish", "px:clear:yes")], [("⬅️ Yo'q", "m:proxies")]]))


@router.callback_query(F.data == "px:clear:yes")
async def px_clear_yes(cb: CallbackQuery, db):
    await cb.answer()
    n = await db.delete_all_proxies()
    counts = await db.proxy_counts()
    await edit(cb.message, f"🗑 <b>{n}</b> ta proksi o'chirildi.\n\n" + T.proxies_text(counts), kb.proxies_menu())


# ----------------------------------------------------------------------- subs
async def render_subs_menu(target: Message, db) -> None:
    acc = await db.count_accounts()
    await edit(target, T.subs_text(acc), kb.subs_menu())


async def render_accounts(target: Message, db) -> None:
    accounts = await db.list_accounts()
    await edit(target, T.accounts_text(accounts), kb.accounts_kb(accounts))


@router.callback_query(F.data == "m:subs")
async def open_subs(cb: CallbackQuery, state: FSMContext, db):
    await cb.answer()
    await state.clear()
    await render_subs_menu(cb.message, db)


@router.callback_query(F.data == "subs:menu")
async def subs_menu_cb(cb: CallbackQuery, state: FSMContext, db):
    await cb.answer()
    await state.clear()
    await render_subs_menu(cb.message, db)


@router.callback_query(F.data == "subs:acc")
async def subs_accounts(cb: CallbackQuery, db):
    await cb.answer()
    await render_accounts(cb.message, db)


@router.callback_query(F.data == "subs:start")
async def subs_start(cb: CallbackQuery, state: FSMContext, db):
    acc = await db.count_accounts()
    if acc.get("active", 0) == 0:
        await cb.answer("Avval akkaunt qo'shing (cookie fayl kerak)", show_alert=True)
        return
    await cb.answer()
    await state.set_state(S.subs_link)
    await state.set_data({"flow": "subs"})
    await edit(cb.message, "🔗 <b>Kanal havolasini yuboring:</b>\n\n"
                           "<code>https://www.youtube.com/@handle</code>\n"
                           "<code>https://www.youtube.com/channel/UC...</code>", kb.back("subs:menu"))


@router.message(S.subs_link)
async def subs_link(msg: Message, state: FSMContext, db):
    parsed = yt.parse_youtube(msg.text or "")
    if not parsed or parsed["kind"] != "channel":
        await msg.answer("❌ Kanal havolasi kerak (@handle yoki /channel/UC...). Qaytadan yuboring yoki /cancel:")
        return
    acc = await db.count_accounts()
    await state.update_data(url=parsed["url"], target=parsed["id"], title=parsed["id"])
    await state.set_state(S.choose)
    await msg.answer(
        f"📺 Kanal: <code>{T.e(parsed['url'])}</code>\n"
        f"👥 Ishlatiladigan faol akkauntlar: <b>{acc.get('active', 0)}</b> ta\n\n🚀 Boshlaymizmi?",
        reply_markup=kb.confirm_kb("subs:go", back_to="m:subs"),
    )


@router.callback_query(F.data == "subs:go")
async def subs_go(cb: CallbackQuery, state: FSMContext, db, cfg, mgr):
    await cb.answer()
    data = await state.get_data()
    if not data.get("url"):
        await edit(cb.message, "⚠️ Ma'lumot yo'qoldi. Qaytadan boshlang.", kb.back("m:subs"))
        return
    acc = await db.count_accounts()
    count = int(acc.get("active", 0))
    workers = await get_workers(db, cfg)
    await state.clear()
    jid = await mgr.submit(
        type_="subs", user_id=cb.from_user.id, chat_id=cb.message.chat.id,
        url=data["url"], title=data.get("title", "kanal"), target=data.get("target", data["url"]),
        params={"workers": max(1, min(workers, count or 1)), "count": count},
    )
    await edit(cb.message, f"✅ Vazifa <b>#{jid}</b> navbatga qo'yildi.", kb.cancel_job(jid))


@router.callback_query(F.data == "sa:add")
async def sa_add(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.set_state(S.subs_add)
    await edit(cb.message, "📄 <b>Cookie faylini yuboring</b>\n\n"
                           "YouTube akkauntining cookie'lari: <code>.json</code> (Playwright storage_state yoki cookie ro'yxati) "
                           "yoki <code>cookies.txt</code> (Netscape formati).\n\n"
                           "<i>Faylni hujjat sifatida yuboring yoki cookie matnini tashlang.</i>", kb.back("subs:acc"))


@router.message(S.subs_add)
async def subs_add_input(msg: Message, state: FSMContext, db, cfg):
    raw = None
    label = ""
    if msg.document:
        doc = msg.document
        if (doc.file_size or 0) > 2_000_000:
            await msg.answer("❌ Fayl juda katta (2 MB dan kichik bo'lsin). Qaytadan yuboring yoki /cancel:")
            return
        try:
            buf = await msg.bot.download(doc)
            raw = buf.read().decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            await msg.answer("❌ Faylni yuklab bo'lmadi. Qaytadan yuboring yoki /cancel:")
            return
        label = doc.file_name or "cookie"
    elif msg.text:
        raw = msg.text
        label = "cookie"
    else:
        await msg.answer("❌ Cookie faylini (.json yoki .txt) yuboring yoki cookie matnini tashlang. /cancel — bekor qilish.")
        return
    try:
        state_obj = cookie_utils.normalize_storage_state(raw or "")
    except ValueError as ex:
        await msg.answer(f"❌ {T.e(ex)}\n\nQaytadan yuboring yoki /cancel:")
        return
    cfg.accounts_dir.mkdir(parents=True, exist_ok=True)
    fname = f"acc_{int(time.time())}_{random.randint(1000, 9999)}.json"
    path = cfg.accounts_dir / fname
    path.write_text(json.dumps(state_obj), encoding="utf-8")
    acc_id = await db.add_account((label or "akkaunt")[:40], str(path))
    await state.clear()
    await msg.answer(
        f"✅ Akkaunt qo'shildi: <b>#{acc_id}</b> ({T.e(label[:40])})\n🍪 Cookie'lar: {len(state_obj['cookies'])} ta",
        reply_markup=kb.after_account_add(),
    )


@router.callback_query(F.data.startswith("sa:del:"))
async def sa_del(cb: CallbackQuery, db):
    await cb.answer()
    try:
        aid = int(cb.data.split(":")[2])
    except (IndexError, ValueError):
        return
    file_path = await db.delete_account(aid)
    if file_path:
        with suppress(Exception):
            Path(file_path).unlink()
    await render_accounts(cb.message, db)


@router.callback_query(F.data == "sa:clear")
async def sa_clear(cb: CallbackQuery, db):
    await cb.answer()
    files = await db.delete_all_accounts()
    for f in files:
        with suppress(Exception):
            Path(f).unlink()
    await render_accounts(cb.message, db)


# ------------------------------------------------------------------- settings
async def render_settings(target: Message, db, cfg) -> None:
    workers = await get_workers(db, cfg)
    watch = await get_watch(db, cfg)
    await edit(target, T.settings_text(workers, watch, cfg.max_workers, cfg.max_views_per_job),
               kb.settings_kb(workers, watch, cfg.max_workers, WATCH_OPTIONS))


@router.callback_query(F.data == "m:settings")
async def open_settings(cb: CallbackQuery, state: FSMContext, db, cfg):
    await cb.answer()
    await state.clear()
    await render_settings(cb.message, db, cfg)


@router.callback_query(F.data.startswith("st:"))
async def st_set(cb: CallbackQuery, db, cfg):
    await cb.answer()
    parts = cb.data.split(":")
    if len(parts) == 3 and parts[2].isdigit():
        key, n = parts[1], int(parts[2])
        if key == "w":
            await db.set_setting("workers", max(1, min(n, cfg.max_workers)))
        elif key == "s":
            await db.set_setting("watch_seconds", max(10, n))
    await render_settings(cb.message, db, cfg)


# ----------------------------------------------------------------------- jobs
@router.callback_query(F.data == "m:jobs")
async def open_jobs(cb: CallbackQuery, state: FSMContext, db):
    await cb.answer()
    await state.clear()
    jobs = await db.list_jobs(10)
    await edit(cb.message, T.jobs_list_text(jobs), kb.jobs_kb(jobs))


@router.callback_query(F.data.startswith("j:cancel:"))
async def job_cancel(cb: CallbackQuery, db, mgr):
    try:
        jid = int(cb.data.split(":")[2])
    except (IndexError, ValueError):
        await cb.answer()
        return
    ok = await mgr.cancel(jid)
    await cb.answer("Bekor qilish yuborildi" if ok else "Bu vazifa faol emas", show_alert=not ok)
    jobs = await db.list_jobs(10)
    await edit(cb.message, T.jobs_list_text(jobs), kb.jobs_kb(jobs))


# ------------------------------------------------------------------------ SMM
async def _find_service(smm, sid: str):
    try:
        for s in await smm.services():
            if str(s.get("service")) == str(sid):
                return s
    except SMMError:
        return None
    return None


def _svc_short(svc: dict) -> dict:
    return {k: svc.get(k) for k in ("service", "name", "min", "max", "rate")}


@router.callback_query(F.data == "m:smm")
async def open_smm(cb: CallbackQuery, state: FSMContext, smm):
    if smm is None:
        await cb.answer("SMM provayder sozlanmagan (.env: SMM_API_URL, SMM_API_KEY)", show_alert=True)
        return
    await cb.answer()
    await state.clear()
    try:
        b = await smm.balance()
        bal = f"{b.get('balance')} {b.get('currency', '')}".strip()
    except SMMError as ex:
        bal = f"⚠️ {T.e(str(ex))}"
    await edit(cb.message, T.smm_menu_text(bal), kb.smm_menu())


@router.callback_query(F.data == "smm:order")
async def smm_order(cb: CallbackQuery, state: FSMContext, smm):
    await cb.answer()
    if smm is None:
        return
    await state.set_state(S.smm_service)
    await edit(cb.message, "🆔 <b>Xizmat ID raqamini yuboring</b>\n\nID ni «🔎 Xizmat qidirish» orqali topishingiz mumkin.",
               kb.back("m:smm"))


@router.callback_query(F.data == "smm:search")
async def smm_search(cb: CallbackQuery, state: FSMContext, smm):
    await cb.answer()
    if smm is None:
        return
    await state.set_state(S.smm_search)
    await edit(cb.message, "🔎 <b>Xizmat qidirish</b>\n\nKalit so'z yuboring (masalan: <code>subscribe</code>, <code>views</code>, <code>like</code>, <code>obunachi</code>):",
               kb.back("m:smm"))


@router.message(S.smm_search)
async def smm_search_input(msg: Message, state: FSMContext, smm):
    if smm is None:
        await state.clear()
        return
    q = (msg.text or "").strip().lower()
    if not q:
        await msg.answer("❌ So'z yuboring yoki /cancel:")
        return
    try:
        services = await smm.services()
    except SMMError as ex:
        await msg.answer(f"❌ {T.e(str(ex))}")
        return
    tokens = q.split()[:4]
    found = []
    for s in services:
        hay = f"{s.get('name', '')} {s.get('category', '')} {s.get('type', '')}".lower()
        if all(tok in hay for tok in tokens):
            found.append(s)
    if not found:
        await msg.answer("😕 Hech narsa topilmadi. Boshqa so'z bilan urinib ko'ring yoki /cancel:")
        return
    found = found[:12]
    lines = [f"🔎 <b>{T.e(q)}</b> — natijalar ({len(found)} ta):", ""]
    rows = []
    for s in found:
        sid = str(s.get("service"))
        name = str(s.get("name") or "?").strip()
        lines.append(
            f"• <code>{T.e(sid)}</code> — {T.e(name[:70])} — {T.e(s.get('rate', '?'))}/1000 "
            f"(min {T.e(s.get('min', '?'))}, max {T.e(s.get('max', '?'))})"
        )
        rows.append([(name[:34] or sid, f"smm:svc:{sid}")])
    rows.append([("⬅️ Orqaga", "m:smm")])
    await msg.answer("\n".join(lines), reply_markup=kb.kb(rows))


@router.callback_query(F.data.startswith("smm:svc:"))
async def smm_pick_service(cb: CallbackQuery, state: FSMContext, smm):
    await cb.answer()
    if smm is None:
        return
    sid = cb.data.split(":", 2)[2]
    svc = await _find_service(smm, sid)
    if svc is None:
        svc = {"service": sid, "name": f"Xizmat {sid}", "min": 1, "max": 100000, "rate": "?"}
    await state.set_state(S.smm_link)
    await state.update_data(smm_service=_svc_short(svc))
    await edit(cb.message, f"🛒 Xizmat: <b>{T.e(str(svc.get('name'))[:80])}</b> (<code>{T.e(sid)}</code>)\n\n"
                           "🔗 Endi havolani yuboring (video yoki kanal linki):", kb.back("m:smm"))


@router.message(S.smm_service)
async def smm_service_input(msg: Message, state: FSMContext, smm):
    if smm is None:
        await state.clear()
        return
    sid = (msg.text or "").strip()
    if not sid.isdigit():
        await msg.answer("❌ Xizmat ID — butun son bo'lishi kerak. Qayta yuboring yoki /cancel:")
        return
    svc = await _find_service(smm, sid)
    if svc is None:
        svc = {"service": sid, "name": f"Xizmat {sid}", "min": 1, "max": 100000, "rate": "?"}
    await state.set_state(S.smm_link)
    await state.update_data(smm_service=_svc_short(svc))
    await msg.answer(f"🛒 Xizmat: <b>{T.e(str(svc.get('name'))[:80])}</b> (<code>{T.e(sid)}</code>)\n\n"
                     "🔗 Havolani yuboring (video yoki kanal linki):")


@router.message(S.smm_link)
async def smm_link_input(msg: Message, state: FSMContext):
    link = (msg.text or "").strip()
    if len(link) < 5 or " " in link:
        await msg.answer("❌ To'g'ri havola yuboring (bo'sh joysiz) yoki /cancel:")
        return
    data = await state.get_data()
    svc = data.get("smm_service") or {}
    await state.update_data(smm_link=link)
    await state.set_state(S.smm_qty)
    await msg.answer(f"🔢 Miqdorni yuboring (min <b>{T.e(svc.get('min', 1))}</b> — max <b>{T.e(svc.get('max', 100000))}</b>):")


@router.message(S.smm_qty)
async def smm_qty_input(msg: Message, state: FSMContext):
    t = (msg.text or "").strip().replace(" ", "").replace(",", "")
    if not t.isdigit():
        await msg.answer("❌ Butun son yuboring yoki /cancel:")
        return
    q = int(t)
    data = await state.get_data()
    svc = data.get("smm_service") or {}
    try:
        mn = int(float(svc.get("min", 1) or 1))
        mx = int(float(svc.get("max", 100000) or 100000))
    except (TypeError, ValueError):
        mn, mx = 1, 100000
    if q < mn:
        await msg.answer(f"❌ Minimal miqdor: {mn}. Qayta yuboring:")
        return
    if q > mx:
        await msg.answer(f"❌ Maksimal miqdor: {mx}. Qayta yuboring:")
        return
    await state.update_data(smm_qty=q)
    await state.set_state(S.choose)
    cost = ""
    with suppress(Exception):
        cost = f"\n💰 Taxminiy narx: <b>{float(str(svc.get('rate'))) * q / 1000:.3f}</b>"
    text = (
        "🧾 <b>Buyurtma tasdiqlash</b>\n\n"
        f"🛒 Xizmat: {T.e(str(svc.get('name'))[:80])} (<code>{T.e(svc.get('service'))}</code>)\n"
        f"🔗 Havola: {T.e(data.get('smm_link'))}\n"
        f"🔢 Miqdor: <b>{q}</b>{cost}"
    )
    await msg.answer(text, reply_markup=kb.confirm_kb("smm:confirm", back_to="m:smm", label="✅ Tasdiqlash"))


@router.callback_query(F.data == "smm:confirm")
async def smm_confirm(cb: CallbackQuery, state: FSMContext, smm):
    if smm is None:
        await cb.answer()
        return
    data = await state.get_data()
    svc = data.get("smm_service") or {}
    link = data.get("smm_link")
    qty = data.get("smm_qty")
    if not (svc.get("service") and link and qty):
        await cb.answer("Ma'lumot yo'q — qaytadan boshlang", show_alert=True)
        return
    await cb.answer("Yuborilmoqda…")
    try:
        oid = await smm.add_order(svc["service"], link, int(qty))
    except SMMError as ex:
        await state.clear()
        await edit(cb.message, f"❌ Buyurtma xatosi: {T.e(str(ex))}", kb.back("m:smm"))
        return
    await state.clear()
    await edit(
        cb.message,
        f"✅ <b>Buyurtma qabul qilindi!</b>\n\n🆔 Buyurtma raqami: <code>{oid}</code>\n"
        f"🛒 {T.e(str(svc.get('name'))[:80])}\n🔗 {T.e(link)}\n🔢 {qty}\n\n"
        "Holatni «📄 Buyurtma holati» orqali tekshiring.",
        kb.back("m:smm"),
    )


@router.callback_query(F.data == "smm:status")
async def smm_status(cb: CallbackQuery, state: FSMContext, smm):
    await cb.answer()
    if smm is None:
        return
    await state.set_state(S.smm_order)
    await edit(cb.message, "🆔 Buyurtma raqamini yuboring:", kb.back("m:smm"))


@router.message(S.smm_order)
async def smm_order_input(msg: Message, state: FSMContext, smm):
    if smm is None:
        await state.clear()
        return
    oid = (msg.text or "").strip().lstrip("#")
    if not oid.isdigit():
        await msg.answer("❌ Buyurtma raqami butun son bo'lsin yoki /cancel:")
        return
    try:
        st = await smm.order_status(oid)
    except SMMError as ex:
        await msg.answer(f"❌ {T.e(str(ex))}")
        return
    text = (
        f"📄 <b>Buyurtma #{T.e(oid)}</b>\n\n"
        f"Holat: <b>{T.e(str(st.get('status', '?')))}</b>\n"
        f"Boshlang'ich: {T.e(str(st.get('start_count', '—')))}\n"
        f"Bajarildi: {T.e(str(st.get('remains', '—')))} qoldi\n"
        f"Narx: {T.e(str(st.get('charge', '—')))}"
    )
    await state.clear()
    await msg.answer(text, reply_markup=kb.back("m:smm"))


# -------------------------------------------------------------------- fallback
@router.message()
async def fallback(msg: Message):
    await msg.answer("🤖 Tushunmadim. /menu — menyu, /cancel — bekor qilish.")
