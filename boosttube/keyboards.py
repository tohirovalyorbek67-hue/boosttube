"""Inline klaviaturalar."""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def kb(rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t, callback_data=d) for t, d in row] for row in rows]
    )


def main_menu(smm_on: bool) -> InlineKeyboardMarkup:
    rows = [
        [("👁 Ko'rishlar", "m:views"), ("⏱ Watch time", "m:watch")],
        [("🔴 Live tomoshabin", "m:live"), ("👥 Obunachilar", "m:subs")],
        [("🧩 Proksilar", "m:proxies"), ("📋 Vazifalar", "m:jobs")],
    ]
    last = [("⚙️ Sozlamalar", "m:settings"), ("❓ Yordam", "m:help")]
    if smm_on:
        last = [("🏪 SMM", "m:smm")] + last
    rows.append(last)
    return kb(rows)


def back(target: str = "m:menu") -> InlineKeyboardMarkup:
    return kb([[("⬅️ Orqaga", target)]])


def options(prefix: str, values, custom_label=None, back_to: str = "m:menu") -> InlineKeyboardMarkup:
    rows = [[(str(v), f"{prefix}{v}") for v in values]]
    if custom_label:
        rows.append([(custom_label, f"{prefix}custom")])
    rows.append([("⬅️ Orqaga", back_to)])
    return kb(rows)


def confirm_kb(cb_data: str, back_to: str = "m:menu", label: str = "🚀 Boshlash") -> InlineKeyboardMarkup:
    return kb([[(label, cb_data)], [("❌ Bekor qilish", back_to)]])


def cancel_job(jid: int) -> InlineKeyboardMarkup:
    return kb([[("⏹ Bekor qilish", f"j:cancel:{jid}")]])


def proxies_menu() -> InlineKeyboardMarkup:
    return kb([
        [("➕ Qo'shish", "px:add"), ("🔍 Tekshirish", "px:test")],
        [("♻️ O'liklarni qayta tiklash", "px:reset"), ("🧹 O'liklarni o'chirish", "px:clean")],
        [("🗑 Hammasini o'chirish", "px:clear")],
        [("⬅️ Orqaga", "m:menu")],
    ])


def after_add_kb() -> InlineKeyboardMarkup:
    return kb([[("🔍 Hoziroq tekshirish", "px:test")], [("⬅️ Proksilar", "m:proxies")]])


def after_test_kb() -> InlineKeyboardMarkup:
    return kb([[("📊 Proksilar", "m:proxies")]])


def subs_menu() -> InlineKeyboardMarkup:
    return kb([
        [("🚀 Obunachi yuborish", "subs:start"), ("👥 Akkauntlar", "subs:acc")],
        [("⬅️ Orqaga", "m:menu")],
    ])


def accounts_kb(accounts: list) -> InlineKeyboardMarkup:
    rows = [[("➕ Akkaunt qo'shish", "sa:add")]]
    for a in accounts[:8]:
        label = (a.get("label") or "akkaunt").strip()[:18]
        rows.append([(f"🗑 #{a['id']} {label}", f"sa:del:{a['id']}")])
    if accounts:
        rows.append([("🗑 Hammasini o'chirish", "sa:clear")])
    rows.append([("⬅️ Orqaga", "subs:menu")])
    return kb(rows)


def after_account_add() -> InlineKeyboardMarkup:
    return kb([[("➕ Yana qo'shish", "sa:add")], [("👥 Akkauntlar", "subs:acc")]])


def settings_kb(workers: int, watch: int, max_workers: int, watch_options) -> InlineKeyboardMarkup:
    w_opts = [n for n in (1, 2, 3, 4) if n <= max_workers]
    rows = [[("✅ " + str(n) if n == workers else str(n), f"st:w:{n}") for n in w_opts]]
    rows.append([("✅ " + str(s) + "s" if s == watch else str(s) + "s", f"st:s:{s}") for s in watch_options])
    rows.append([("⬅️ Orqaga", "m:menu")])
    return kb(rows)


def jobs_kb(jobs: list) -> InlineKeyboardMarkup:
    rows = []
    for j in jobs:
        if j["status"] in ("queued", "running"):
            rows.append([(f"⏹ #{j['id']} bekor qilish", f"j:cancel:{j['id']}")])
    rows.append([("🔄 Yangilash", "m:jobs"), ("⬅️ Orqaga", "m:menu")])
    return kb(rows)


def smm_menu() -> InlineKeyboardMarkup:
    return kb([
        [("🛒 Buyurtma berish", "smm:order"), ("🔎 Xizmat qidirish", "smm:search")],
        [("📄 Buyurtma holati", "smm:status")],
        [("⬅️ Orqaga", "m:menu")],
    ])
