"""Barcha matnlar (o'zbek tilida)."""
from __future__ import annotations

import json
import time
from html import escape as _escape


def e(value) -> str:
    return _escape(str(value if value is not None else ""), quote=False)


TYPE_LABELS = {
    "views": "👁 Ko'rishlar",
    "watch": "⏱ Watch time",
    "live": "🔴 Live tomoshabin",
    "subs": "👥 Obunachilar",
}

STATUS_LABELS = {
    "queued": "⏳ Navbatda",
    "running": "🚀 Ishlamoqda",
    "done": "✅ Tugadi",
    "cancelled": "⏹ Bekor qilindi",
    "error": "❌ Xato",
}

REASON_LABELS = {
    "bot_check": "YouTube bot tekshiruvi (proksini almashtiring)",
    "timeout": "Sahifa yuklanmadi (sekin/o'lik proksi)",
    "proxy": "Proksi xatosi",
    "no_play": "Video ijro etilmadi",
    "error": "Kutilmagan xato",
    "login": "Akkaunt kirmagan (cookie eskirgan)",
    "no_button": "Obuna tugmasi topilmadi",
    "no_accounts": "Akkaunt yo'q (cookie qo'shing)",
    "cancelled": "Bekor qilindi",
}

HELP_TEXT = """❓ <b>Yordam</b>

<b>👁 Ko'rishlar</b> — YouTube video yoki Shorts ga brauzer orqali ko'rish yuboradi. Har bir ko'rish alohida proksi va brauzer sessiyasida ~45 soniya tomosha qiladi.

<b>⏱ Watch time</b> — bir nechta sessiya uzoq vaqt (daqiqalab) tomosha qiladi — watch hours uchun.

<b>🔴 Live tomoshabin</b> — live stream ga tomoshabin qo'shadi, belgilangan daqiqalar davomida ushlab turadi.

<b>👥 Obunachilar</b> — YouTube akkauntlarining cookie fayllari orqali kanalga obuna bo'ladi (har bir akkaunt — 1 ta obunachi).

<b>🧩 Proksilar</b> — proksi qo'shish, tekshirish va o'chirish. Proksisiz ko'rishlar odatda hisoblanmaydi!

Proksi formatlari:
<code>host:port</code>
<code>host:port:user:pass</code>
<code>user:pass@host:port</code>
<code>http://user:pass@host:port</code>
<code>socks5://user:pass@host:port</code>

⚠️ <i>Diqqat: sun'iy ko'rish/obunachi YouTube qoidalarini buzadi — kanal ogohlantirish yoki blok olishi mumkin. Proksi sifati va YouTube yangilanishlariga natija bog'liq.</i>"""


def fmt_dur(seconds) -> str:
    s = int(max(0, seconds or 0))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{sec:02d}"
    return f"{m:02d}:{sec:02d}"


def ago(ts) -> str:
    if not ts:
        return "—"
    diff = int(max(0, time.time() - float(ts)))
    if diff < 60:
        return "hozir"
    if diff < 3600:
        return f"{diff // 60} daq oldin"
    if diff < 86400:
        return f"{diff // 3600} soat oldin"
    return f"{diff // 86400} kun oldin"


def progress_bar(done: int, total: int, width: int = 12) -> str:
    if total <= 0:
        return ""
    filled = int(width * min(done, total) / total)
    return "▓" * filled + "░" * (width - filled)


def _loads(raw) -> dict:
    try:
        v = json.loads(raw or "{}")
        return v if isinstance(v, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def job_params_line(job: dict) -> str:
    params = job.get("params") or {}
    t = job.get("type")
    if t == "views":
        return f"🔢 {params.get('count', '?')} ta ko'rish • har biri ~{params.get('watch_seconds', '?')} s"
    if t == "watch":
        return f"🔢 {params.get('count', '?')} sessiya × {params.get('minutes', '?')} daqiqa"
    if t == "live":
        return f"🔢 {params.get('count', '?')} tomoshabin × {params.get('minutes', '?')} daqiqa"
    if t == "subs":
        return f"👥 {params.get('count', '?')} ta akkaunt"
    return ""


def job_queued_text(job: dict) -> str:
    lines = [
        f"⏳ <b>Vazifa #{job['id']}</b> navbatga qo'yildi — {TYPE_LABELS.get(job['type'], job['type'])}",
    ]
    if job.get("title"):
        lines.append(f"🎬 <b>{e(job['title'])}</b>")
    lines.append(f"🔗 {e(job.get('url', ''))}")
    line = job_params_line(job)
    if line:
        lines.append(line)
    lines.append(f"👷 Workerlar: {job.get('params', {}).get('workers', '?')}")
    return "\n".join(lines)


def job_progress_text(job: dict, p) -> str:
    params = job.get("params") or {}
    total = int(params.get("count") or 0)
    done = p.ok + p.failed
    elapsed = int(time.time() - (p.started or time.time()))
    lines = [f"🚀 <b>Vazifa #{job['id']}</b> — {TYPE_LABELS.get(job['type'], job['type'])}"]
    if job.get("title"):
        lines.append(f"🎬 <b>{e(job['title'])}</b>")
    lines.append(f"🔗 {e(job.get('url', ''))}")
    lines.append("")
    if total:
        pct = min(100, int(done * 100 / total))
        lines.append(f"📊 Bajarildi: <b>{done}/{total}</b>  (✅ {p.ok}  ❌ {p.failed})")
        lines.append(f"{progress_bar(done, total)} {pct}%")
    else:
        lines.append(f"📊 Bajarildi: <b>{done}</b>  (✅ {p.ok}  ❌ {p.failed})")
    lines.append(f"👷 Workerlar: {p.workers or '—'} • 🧩 Proksilar: {p.proxies}")
    lines.append(f"⏱ {fmt_dur(elapsed)}")
    if job["type"] in ("views", "watch", "live") and p.proxies == 0:
        lines.append("")
        lines.append("⚠️ <i>Proksisiz rejim — ko'rishlar hisoblanmasligi mumkin.</i>")
    return "\n".join(lines)


def job_final_text(job: dict, summary: dict, status: str) -> str:
    params = job.get("params") or {}
    total = int(params.get("count") or 0)
    ok = int(summary.get("ok", 0) or 0)
    failed = int(summary.get("failed", 0) or 0)
    started = job.get("started") or time.time()
    finished = job.get("finished") or time.time()
    lines = [f"{STATUS_LABELS.get(status, status)} — <b>Vazifa #{job['id']}</b> ({TYPE_LABELS.get(job['type'], job['type'])})"]
    if job.get("title"):
        lines.append(f"🎬 <b>{e(job['title'])}</b>")
    lines.append(f"🔗 {e(job.get('url', ''))}")
    lines.append("")
    lines.append(f"✅ Muvaffaqiyatli: <b>{ok}</b>")
    if failed:
        lines.append(f"❌ Xato: <b>{failed}</b>")
    if total:
        lines.append(f"📊 Jami: <b>{ok + failed}/{total}</b>")
    lines.append(f"⏱ Davomiylik: {fmt_dur(max(0, finished - started))}")
    reasons = summary.get("reasons") or {}
    items = [(k, v) for k, v in reasons.items() if k != "ok" and v]
    if items:
        lines.append("")
        lines.append("<b>Sabablar:</b>")
        for key, n in sorted(items, key=lambda kv: -kv[1]):
            lines.append(f"• {REASON_LABELS.get(key, key)}: <b>{n}</b>")
    if summary.get("error"):
        lines.append("")
        lines.append(f"⚠️ Xato: <code>{e(summary['error'])}</code>")
    return "\n".join(lines)


def jobs_list_text(jobs: list) -> str:
    lines = ["📋 <b>Oxirgi vazifalar</b>", ""]
    if not jobs:
        lines.append("Hozircha vazifalar yo'q.")
        return "\n".join(lines)
    for j in jobs:
        icon = STATUS_LABELS.get(j["status"], j["status"]).split(" ")[0]
        params = _loads(j.get("params"))
        total = params.get("count")
        prog = f"{j['ok'] + j['failed']}/{total}" if total else "—"
        title = (j.get("title") or "").strip() or "—"
        when = ago(j.get("finished") or j.get("started") or j.get("created"))
        lines.append(f"#{j['id']} {icon} {TYPE_LABELS.get(j['type'], j['type'])} — {prog} — {e(title[:42])} ({when})")
    return "\n".join(lines)


def menu_text(counts: dict, accounts: dict, watch: int, workers: int, smm_on: bool) -> str:
    pool = counts.get("ok", 0) + counts.get("unknown", 0)
    lines = [
        "🚀 <b>BoostTube</b> — YouTube boshqaruv paneli",
        "",
        f"🧩 Proksilar: <b>{pool}</b> ishlatiladi / {counts.get('total', 0)} ta  (✅ {counts.get('ok', 0)} • ❔ {counts.get('unknown', 0)} • ❌ {counts.get('dead', 0)})",
        f"👥 Akkauntlar: <b>{accounts.get('active', 0)}</b> ta faol / {accounts.get('total', 0)} ta",
        f"👷 Workerlar: <b>{workers}</b> ta",
        f"⏱ Standart tomosha: <b>{watch}</b> s",
        f"🏪 SMM provayder: {'✅ yoqilgan' if smm_on else '— sozlanmagan'}",
    ]
    if pool == 0:
        lines.append("")
        lines.append("⚠️ <i>Proksi qo'shilmagan — ko'rishlar hisoblanmasligi mumkin.</i>")
    return "\n".join(lines)


VIEWS_PROMPT = """👁 <b>Ko'rishlar</b>

🔗 YouTube video yoki Shorts havolasini yuboring:
<i>masalan: https://youtu.be/dQw4w9WgXcQ</i>"""

WATCH_PROMPT = """⏱ <b>Watch time</b>

🔗 YouTube video havolasini yuboring (uzoq tomosha qilinadi):
<i>masalan: https://www.youtube.com/watch?v=dQw4w9WgXcQ</i>"""

LIVE_PROMPT = """🔴 <b>Live tomoshabin</b>

🔗 Live stream havolasini yuboring:
<i>masalan: https://www.youtube.com/watch?v=...</i>"""


def no_proxy_warning(counts: dict) -> str:
    if counts.get("ok", 0) + counts.get("unknown", 0) > 0:
        return ""
    return "\n\n⚠️ <b>Proksi yo'q!</b> Proksisiz ko'rishlar hisoblanmasligi mumkin. 🧩 Proksilar bo'limida qo'shing."


def proxies_text(counts: dict) -> str:
    return (
        "🧩 <b>Proksilar</b>\n\n"
        f"Jami: <b>{counts.get('total', 0)}</b>\n"
        f"✅ Ishlaydi: <b>{counts.get('ok', 0)}</b>\n"
        f"❔ Tekshirilmagan: <b>{counts.get('unknown', 0)}</b>\n"
        f"❌ O'lik: <b>{counts.get('dead', 0)}</b>\n\n"
        "Formatlar: <code>host:port</code>, <code>host:port:user:pass</code>, "
        "<code>user:pass@host:port</code>, <code>http://...</code>, <code>socks5://...</code>"
    )


PROXY_ADD_PROMPT = """➕ <b>Proksi qo'shish</b>

Proksilarni yuboring — har biri yangi qatorda yoki bo'sh joy bilan ajratilgan (bir vaqtda ko'pini tashlash mumkin):

<code>185.1.2.3:8080</code>
<code>185.1.2.4:8080:user:pass</code>
<code>user:pass@185.1.2.5:8080</code>
<code>socks5://user:pass@185.1.2.6:1080</code>

<i>HTTP va SOCKS5 qo'llab-quvvatlanadi.</i>"""


def subs_text(accounts: dict) -> str:
    return (
        "👥 <b>Obunachilar</b>\n\n"
        "Bot akkauntsiz obuna qila olmaydi — shuning uchun YouTube akkauntlarining cookie fayllari kerak "
        "(<code>.json</code> yoki <code>cookies.txt</code>). Har bir akkaunt = 1 ta obunachi.\n\n"
        f"👥 Faol akkauntlar: <b>{accounts.get('active', 0)}</b> ta\n"
        f"🚫 Eskirgan (invalid): <b>{accounts.get('invalid', 0)}</b> ta\n\n"
        "1) «👥 Akkauntlar» → ➕ Akkaunt qo'shish → cookie faylini yuboring\n"
        "2) «🚀 Obunachi yuborish» → kanal havolasi → Boshlash"
    )


def accounts_text(accounts: list) -> str:
    lines = ["👥 <b>Akkauntlar</b>", ""]
    if not accounts:
        lines.append("Hozircha akkaunt yo'q. ➕ orqali cookie fayl qo'shing.")
    for a in accounts:
        icon = "✅" if a["status"] == "active" else "🚫"
        used = f" • oxirgi: {ago(a['last_used'])}" if a.get("last_used") else ""
        lines.append(f"{icon} <b>#{a['id']}</b> {e((a.get('label') or 'akkaunt')[:32])}{used}")
    return "\n".join(lines)


def settings_text(workers: int, watch: int, max_workers: int, max_views: int) -> str:
    return (
        "⚙️ <b>Sozlamalar</b>\n\n"
        f"👷 Workerlar (bir vaqtda ochiq brauzerlar): <b>{workers}</b> / {max_workers}\n"
        f"⏱ Standart tomosha vaqti: <b>{watch}</b> s\n"
        f"📈 Bir vazifada maks. ko'rish: <b>{max_views}</b> ta\n\n"
        "<i>Workerlar qancha ko'p bo'lsa, server RAM/CPU sig'imi shuncha kerak.</i>"
    )


def smm_menu_text(balance: str) -> str:
    return (
        "🏪 <b>SMM buyurtma</b>\n\n"
        f"💰 Balans: <b>{balance}</b>\n\n"
        "Bu bo'lim buyurtmalarni tayyor SMM provayder orqali yuboradi (obunachi, ko'rish, layk va h.k.)."
    )
