"""Handlerlar + JobManager oqimlari (Telegram tarmog'isiz, fake bot va fake engine bilan)."""
import asyncio
import json
import time
from datetime import datetime

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Chat, Message, User

from boosttube import handlers as H
from boosttube import jobs as jobs_mod
from boosttube import yt
from boosttube.config import Config
from boosttube.db import Database
from boosttube.engine import EngineContext
from boosttube.engine import subs as subs_engine
from boosttube.engine import views as views_engine
from boosttube.jobs import JobManager

UID = 555
CHAT = 555
MSG_ID = 10


class FakeSent:
    def __init__(self, message_id, chat_id):
        self.message_id = message_id
        self.chat_id = chat_id


class FakeBot:
    def __init__(self):
        self.sent = []
        self.edits = []
        self._mid = 1000

    async def send_message(self, chat_id, text, reply_markup=None, **kw):
        self._mid += 1
        self.sent.append({"chat_id": chat_id, "text": text, "markup": reply_markup})
        return FakeSent(self._mid, chat_id)

    async def edit_message_text(self, text, chat_id, message_id, reply_markup=None, **kw):
        self.edits.append({"chat_id": chat_id, "message_id": message_id, "text": text, "markup": reply_markup})
        return True


def make_message(text=None, chat_type="private", document=None, uid=UID, message_id=MSG_ID) -> Message:
    return Message(
        message_id=message_id,
        date=datetime.now(),
        chat=Chat(id=CHAT if chat_type == "private" else -100, type=chat_type),
        from_user=User(id=uid, is_bot=False, first_name="Ali"),
        text=text,
        document=document,
    )


def make_callback(data: str, uid=UID) -> CallbackQuery:
    return CallbackQuery(
        id="1",
        from_user=User(id=uid, is_bot=False, first_name="Ali"),
        chat_instance="x",
        data=data,
        message=make_message(text="old", uid=uid, message_id=MSG_ID),
    )


@pytest.fixture
def tg(monkeypatch):
    log = {"answers": [], "edits": [], "cb": []}

    async def fake_answer(self, text=None, reply_markup=None, **kw):
        log["answers"].append({"chat_id": self.chat.id, "text": text or "", "markup": reply_markup})
        return None

    async def fake_edit_text(self, text=None, reply_markup=None, **kw):
        log["edits"].append({
            "chat_id": self.chat.id, "message_id": self.message_id,
            "text": text or "", "markup": reply_markup,
        })
        return None

    async def fake_cb_answer(self, text=None, show_alert=False, **kw):
        log["cb"].append({"text": text or "", "alert": bool(show_alert)})
        return True

    monkeypatch.setattr(Message, "answer", fake_answer)
    monkeypatch.setattr(Message, "edit_text", fake_edit_text)
    monkeypatch.setattr(CallbackQuery, "answer", fake_cb_answer)
    return log


def kb_data(markup):
    if markup is None:
        return []
    return [[b.callback_data for b in row] for row in markup.inline_keyboard]


class Harness:
    def __init__(self, tmp_path, monkeypatch, tg):
        self.tg = tg
        self.cfg = Config(
            bot_token="test", owner_ids={UID}, data_dir=tmp_path,
            max_workers=2, default_watch_seconds=45, max_views_per_job=200,
            default_live_minutes=10,
        )
        self.db = None
        self.bot = FakeBot()
        self.mgr = None
        self.state = None
        self.view_jobs = []
        self.subs_jobs = []
        self.fail_view = None  # agar Exception bo'lsa — engine xato beradi
        self._tg_storage = MemoryStorage()
        self._monkeypatch = monkeypatch
        self._install_engines()

    def _install_engines(self):
        harness = self

        async def fake_views(job, ctx, progress, cancel):
            harness.view_jobs.append(job)
            progress.note(workers=job["params"].get("workers", 1), proxies=0)
            if harness.fail_view is not None:
                raise harness.fail_view
            await progress.record("ok")
            await progress.record("ok")
            await progress.record("bot_check")
            if cancel.is_set():
                return {"ok": progress.ok, "failed": progress.failed, "reasons": dict(progress.reasons)}
            return {
                "ok": progress.ok, "failed": progress.failed, "workers": 1,
                "proxies": 0, "reasons": dict(progress.reasons),
            }

        async def fake_subs(job, ctx, progress, cancel):
            harness.subs_jobs.append(job)
            progress.note(workers=1, proxies=0)
            await progress.record("ok")
            await progress.record("no_accounts")
            return {"ok": progress.ok, "failed": progress.failed, "reasons": dict(progress.reasons)}

        self._monkeypatch.setattr(jobs_mod.views, "run_view_job", fake_views)
        self._monkeypatch.setattr(jobs_mod.subs, "run_subs_job", fake_subs)

    async def __aenter__(self):
        self.db = Database(self.cfg.data_dir / "test.db")
        await self.db.init()
        ctx = EngineContext(browser=None, db=self.db, cfg=self.cfg)
        self.mgr = JobManager(db=self.db, ctx=ctx, bot=self.bot)
        self.mgr.start()
        self.state = FSMContext(
            storage=self._tg_storage, key=StorageKey(bot_id=1, chat_id=CHAT, user_id=UID)
        )
        return self

    async def __aexit__(self, *exc):
        await self.mgr.stop()
        await self.db.close()

    async def wait_job(self, jid, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = await self.db.get_job(jid)
            if job["status"] in ("done", "error", "cancelled"):
                return job
            await asyncio.sleep(0.02)
        raise AssertionError(f"Vazifa #{jid} tugamadi")

    async def last_job(self):
        jobs = await self.db.list_jobs(1)
        return jobs[0] if jobs else None


# ------------------------------------------------------------------ start/menu
async def test_start_and_menus(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        msg = make_message("/start")
        await H.cmd_start(msg, h.state, h.db, h.cfg, None)
        assert "Salom, <b>Ali</b>" in tg["answers"][-1]["text"]
        assert "Proksi qo'shilmagan" in tg["answers"][-1]["text"]
        assert kb_data(tg["answers"][-1]["markup"])[-1] == ["m:settings", "m:help"]

        await H.open_help(make_callback("m:help"), h.state)
        assert "Yordam" in tg["edits"][-1]["text"]
        assert kb_data(tg["edits"][-1]["markup"]) == [["m:menu"]]

        await H.cmd_id(make_message("/id"))
        assert str(UID) in tg["answers"][-1]["text"]

        await H.cmd_cancel(make_message("/cancel"), h.state, h.db, h.cfg, None)
        assert "Bekor qilindi" in tg["answers"][-1]["text"]


# ------------------------------------------------------------------ views flow
async def test_views_flow_full(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        monkeypatch.setattr(yt, "fetch_video_info", lambda url: _async_return(("Video <1> & Co", "Author")))

        await H.open_views(make_callback("m:views"), h.state, h.db)
        assert "Ko'rishlar" in tg["edits"][-1]["text"]
        assert "Proksi yo'q" in tg["edits"][-1]["text"]
        assert await h.state.get_state() == H.S.link.state
        assert (await h.state.get_data())["flow"] == "views"

        # noto'g'ri havola
        await H.on_link(make_message("salom"), h.state, h.cfg)
        assert "o'xshamadi" in tg["answers"][-1]["text"]
        assert await h.state.get_state() == H.S.link.state

        # kanal havolasi ham qabul qilinmaydi
        await H.on_link(make_message("https://www.youtube.com/@MrBeast"), h.state, h.cfg)
        assert "kanal havolasi" in tg["answers"][-1]["text"]

        await H.on_link(make_message("https://youtu.be/dQw4w9WgXcQ"), h.state, h.cfg)
        assert await h.state.get_state() == H.S.choose.state
        data = await h.state.get_data()
        assert data["url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        assert data["title"] == "Video <1> & Co" and data["vid"] == "dQw4w9WgXcQ"
        last = tg["answers"][-1]
        assert "Video &lt;1&gt; &amp; Co" in last["text"] and "maks. 200" in last["text"]
        assert kb_data(last["markup"])[0] == ["v:c:10", "v:c:25", "v:c:50", "v:c:100"]
        assert kb_data(last["markup"])[1] == ["v:c:custom"]

        await H.views_count(make_callback("v:c:25"), h.state, h.db, h.cfg, h.mgr)
        job = await h.wait_job((await h.last_job())["id"])
        assert job["status"] == "done", job
        assert job["type"] == "views" and job["target"] == "dQw4w9WgXcQ"
        assert json.loads(job["params"]) == {"count": 25, "workers": 2, "watch_seconds": 45}
        assert job["ok"] == 2 and job["failed"] == 1
        assert (await h.state.get_data()) == {}
        assert h.view_jobs and h.view_jobs[0]["id"] == job["id"]

        # FakeBot: navbat xabari + progress/final tahrirlari
        assert any("navbatga qo'yildi" in m["text"] for m in h.bot.sent)
        edits = [e["text"] for e in h.bot.edits]
        assert any("Muvaffaqiyatli: <b>2</b>" in t for t in edits)
        final = edits[-1]
        assert "✅ Tugadi" in final and "bot tekshiruvi" in final
        assert "Muvaffaqiyatli: <b>2</b>" in final and "Jami: <b>3/25</b>" in final

        # jobs ro'yxati
        await H.open_jobs(make_callback("m:jobs"), h.state, h.db)
        assert f"#{job['id']}" in tg["edits"][-1]["text"] and "Video &lt;1&gt; &amp; Co" in tg["edits"][-1]["text"]


async def _async_return(value):
    return value


async def test_views_custom_count_validation(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        monkeypatch.setattr(yt, "fetch_video_info", lambda url: _async_return((None, None)))
        await H.open_views(make_callback("m:views"), h.state, h.db)
        await H.on_link(make_message("dQw4w9WgXcQ"), h.state, h.cfg)
        assert "YouTube video" in tg["answers"][-1]["text"]

        await H.views_count(make_callback("v:c:custom"), h.state, h.db, h.cfg, h.mgr)
        assert await h.state.get_state() == H.S.custom.state
        assert "1–200" in tg["edits"][-1]["text"]

        await H.custom_number(make_message("abc"), h.state, h.db, h.cfg, h.mgr)
        assert "Butun son" in tg["answers"][-1]["text"]
        await H.custom_number(make_message("0"), h.state, h.db, h.cfg, h.mgr)
        assert "1 dan 200" in tg["answers"][-1]["text"]
        await H.custom_number(make_message("201"), h.state, h.db, h.cfg, h.mgr)
        assert "1 dan 200" in tg["answers"][-1]["text"]
        assert await h.last_job() is None

        await H.custom_number(make_message("7"), h.state, h.db, h.cfg, h.mgr)
        job = await h.wait_job((await h.last_job())["id"])
        assert json.loads(job["params"])["count"] == 7
        assert job["status"] == "done"

        # eskirgan holat
        await H.custom_number(make_message("5"), h.state, h.db, h.cfg, h.mgr)
        assert "Holat eskirgan" in tg["answers"][-1]["text"] or "Butun son" in tg["answers"][-1]["text"]


# ------------------------------------------------------------- watch / live flows
async def test_watch_flow_custom(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        monkeypatch.setattr(yt, "fetch_video_info", lambda url: _async_return(("Watch me", "A")))
        await H.open_watch(make_callback("m:watch"), h.state, h.db)
        await H.on_link(make_message("https://www.youtube.com/watch?v=dQw4w9WgXcQ"), h.state, h.cfg)
        assert kb_data(tg["answers"][-1]["markup"])[0] == ["w:s:1", "w:s:3", "w:s:5", "w:s:10"]

        await H.watch_sessions(make_callback("w:s:3"), h.state, h.db, h.cfg)
        txt = tg["edits"][-1]["text"]
        assert "3 ta sessiya" in txt and "None" not in txt
        assert (await h.state.get_data())["sessions"] == 3
        assert kb_data(tg["edits"][-1]["markup"])[0] == ["w:m:5", "w:m:10", "w:m:30", "w:m:60"]

        await H.watch_minutes(make_callback("w:m:custom"), h.state, h.db, h.cfg, h.mgr)
        assert await h.state.get_state() == H.S.custom.state
        await H.custom_number(make_message("241"), h.state, h.db, h.cfg, h.mgr)
        assert "1 dan 240" in tg["answers"][-1]["text"]
        await H.custom_number(make_message("15"), h.state, h.db, h.cfg, h.mgr)
        job = await h.wait_job((await h.last_job())["id"])
        assert job["type"] == "watch"
        assert json.loads(job["params"]) == {"count": 3, "minutes": 15, "workers": 2}
        assert job["status"] == "done"


async def test_watch_flow_preset_and_sessions_custom(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        monkeypatch.setattr(yt, "fetch_video_info", lambda url: _async_return(("W", "A")))
        await H.open_watch(make_callback("m:watch"), h.state, h.db)
        await H.on_link(make_message("dQw4w9WgXcQ"), h.state, h.cfg)
        await H.watch_sessions(make_callback("w:s:custom"), h.state, h.db, h.cfg)
        await H.custom_number(make_message("4"), h.state, h.db, h.cfg, h.mgr)
        assert await h.state.get_state() == H.S.choose.state
        assert "4 ta sessiya" in tg["answers"][-1]["text"]
        await H.watch_minutes(make_callback("w:m:30"), h.state, h.db, h.cfg, h.mgr)
        job = await h.wait_job((await h.last_job())["id"])
        assert json.loads(job["params"]) == {"count": 4, "minutes": 30, "workers": 2}


async def test_live_flow(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        monkeypatch.setattr(yt, "fetch_video_info", lambda url: _async_return(("Live!", "A")))
        await H.open_live(make_callback("m:live"), h.state, h.db)
        await H.on_link(make_message("https://www.youtube.com/live/abcdefghijk"), h.state, h.cfg)
        assert kb_data(tg["answers"][-1]["markup"])[0] == ["l:v:5", "l:v:10", "l:v:25", "l:v:50"]

        await H.live_viewers(make_callback("l:v:10"), h.state, h.db, h.cfg)
        txt = tg["edits"][-1]["text"]
        assert "10 ta tomoshabin" in txt and "None" not in txt
        assert kb_data(tg["edits"][-1]["markup"])[0] == ["l:m:10", "l:m:30", "l:m:60"]

        await H.live_minutes(make_callback("l:m:30"), h.state, h.db, h.cfg, h.mgr)
        job = await h.wait_job((await h.last_job())["id"])
        assert job["type"] == "live"
        assert json.loads(job["params"]) == {"count": 10, "minutes": 30, "workers": 2}
        assert job["status"] == "done"


async def test_live_custom_viewers_and_minutes(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        monkeypatch.setattr(yt, "fetch_video_info", lambda url: _async_return((None, None)))
        await H.open_live(make_callback("m:live"), h.state, h.db)
        await H.on_link(make_message("abcdefghijk"), h.state, h.cfg)
        await H.live_viewers(make_callback("l:v:custom"), h.state, h.db, h.cfg)
        await H.custom_number(make_message("77"), h.state, h.db, h.cfg, h.mgr)
        assert "77 ta tomoshabin" in tg["answers"][-1]["text"]
        await H.live_minutes(make_callback("l:m:custom"), h.state, h.db, h.cfg, h.mgr)
        await H.custom_number(make_message("5"), h.state, h.db, h.cfg, h.mgr)
        job = await h.wait_job((await h.last_job())["id"])
        assert json.loads(job["params"]) == {"count": 77, "minutes": 5, "workers": 2}


async def test_choose_fallback(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        await H.choose_fallback(make_message("x"))
        assert "tugmalardan" in tg["answers"][-1]["text"]


# --------------------------------------------------------------------- proxies
async def test_proxies_add_and_list(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        await H.px_add(make_callback("px:add"), h.state)
        assert await h.state.get_state() == H.S.proxy_add.state

        await H.px_add_text(make_message("bu yerda proksi yo'q"), h.state, h.db)
        assert "topilmadi" in tg["answers"][-1]["text"]

        text = "1.2.3.4:8080\nuser:pass@5.6.7.8:3128\nsocks5://9.9.9.9:1080\nbuzuq-qator"
        await H.px_add_text(make_message(text), h.state, h.db)
        out = tg["answers"][-1]["text"]
        assert "<b>3</b> ta proksi qo'shildi" in out and "Xato qatorlar: <b>1</b>" in out
        assert await h.state.get_state() is None
        assert (await h.db.proxy_counts())["total"] == 3
        assert kb_data(tg["answers"][-1]["markup"])[0] == ["px:test"]

        # takroriy
        await H.px_add(make_callback("px:add"), h.state)
        await H.px_add_text(make_message("1.2.3.4:8080"), h.state, h.db)
        out = tg["answers"][-1]["text"]
        assert "<b>0</b> ta proksi qo'shildi" in out and "Takroriy (allaqachon bor): <b>1</b>" in out

        # menyu
        await H.open_proxies(make_callback("m:proxies"), h.state, h.db)
        assert "Jami: <b>3</b>" in tg["edits"][-1]["text"]


async def test_proxy_test_handler(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        # proksi yo'q — alert
        await H.px_test(make_callback("px:test"), h.db, h.cfg)
        assert tg["cb"][-1]["alert"] is True
        assert len(tg["cb"]) == 1  # ikki marta javob berilmadi

        await h.db.add_proxies([
            {"scheme": "http", "host": "1.1.1.1", "port": 80},
            {"scheme": "http", "host": "2.2.2.2", "port": 80},
            {"scheme": "socks5", "host": "3.3.3.3", "port": 1080},
        ])

        async def fake_test_proxy(proxy, timeout=12.0):
            if proxy.host == "1.1.1.1":
                return {"ok": True, "latency_ms": 100, "ip": "1.1.1.1"}
            if proxy.host == "2.2.2.2":
                return {"ok": True, "latency_ms": 300, "ip": "2.2.2.2"}
            return {"ok": False, "error": "TimeoutError"}

        monkeypatch.setattr(H, "test_proxy", fake_test_proxy)
        await H.px_test(make_callback("px:test"), h.db, h.cfg)
        out = tg["edits"][-1]["text"]
        assert "Ishlaydi: <b>2</b>" in out and "O'lik: <b>1</b>" in out and "200 ms" in out
        counts = await h.db.proxy_counts()
        assert counts["ok"] == 2 and counts["dead"] == 1
        assert tg["cb"][-1] == {"text": "", "alert": False}

        await H.px_reset(make_callback("px:reset"), h.db)
        assert "1</b> ta o'lik proksi qayta" in tg["edits"][-1]["text"]
        assert (await h.db.proxy_counts())["unknown"] == 1

        # yana o'lik qilib, tozalash
        rows = await h.db.list_proxies()
        await h.db.set_proxy_test(rows[0]["id"], False)
        await H.px_clean(make_callback("px:clean"), h.db)
        assert "1</b> ta o'lik proksi o'chirildi" in tg["edits"][-1]["text"]
        assert (await h.db.proxy_counts())["total"] == 2

        await H.px_clear(make_callback("px:clear"))
        assert kb_data(tg["edits"][-1]["markup"])[0] == ["px:clear:yes"]
        await H.px_clear_yes(make_callback("px:clear:yes"), h.db)
        assert (await h.db.proxy_counts())["total"] == 0


# ------------------------------------------------------------------------ subs
COOKIE_STATE = json.dumps({
    "cookies": [
        {"name": "SID", "value": "abc", "domain": ".youtube.com", "path": "/", "secure": True},
        {"name": "HSID", "value": "def", "domain": ".google.com", "path": "/", "secure": True},
    ],
    "origins": [],
})

COOKIE_NETSCAPE = ".youtube.com\tTRUE\t/\tTRUE\t1900000000\tSID\tabc\n"


async def test_subs_accounts_and_flow(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        # akkauntsiz boshlash
        await H.subs_start(make_callback("subs:start"), h.state, h.db)
        assert tg["cb"][-1]["alert"] is True and "akkaunt" in tg["cb"][-1]["text"].lower()
        assert await h.state.get_state() is None

        await H.open_subs(make_callback("m:subs"), h.state, h.db)
        assert "Faol akkauntlar: <b>0</b>" in tg["edits"][-1]["text"]

        # 1-akkaunt: JSON matn
        await H.sa_add(make_callback("sa:add"), h.state)
        assert await h.state.get_state() == H.S.subs_add.state
        await H.subs_add_input(make_message(COOKIE_STATE), h.state, h.db, h.cfg)
        out = tg["answers"][-1]["text"]
        assert "#1" in out and "Cookie'lar: 2 ta" in out
        assert await h.state.get_state() is None
        assert len(await h.db.list_accounts()) == 1

        # noto'g'ri cookie
        await H.sa_add(make_callback("sa:add"), h.state)
        await H.subs_add_input(make_message("salom"), h.state, h.db, h.cfg)
        assert "Cookie topilmadi" in tg["answers"][-1]["text"]
        assert await h.state.get_state() == H.S.subs_add.state
        assert len(await h.db.list_accounts()) == 1

        # 2-akkaunt: hujjat (Netscape cookies.txt)
        from aiogram.types import Document

        class FakeBuf:
            def __init__(self, data):
                self._d = data

            def read(self):
                return self._d

        class FakeDownloadBot:
            async def download(self, doc, *a, **kw):
                return FakeBuf(COOKIE_NETSCAPE.encode())

        doc = Document(file_id="f1", file_unique_id="u1", file_name="cookies.txt", file_size=100)
        msg = make_message(document=doc)
        msg._bot = FakeDownloadBot()
        await H.subs_add_input(msg, h.state, h.db, h.cfg)
        assert "#2" in tg["answers"][-1]["text"]
        accs = await h.db.list_accounts()
        assert len(accs) == 2
        for a in accs:
            saved = json.loads(open(a["file"], encoding="utf-8").read())
            assert saved["cookies"]

        # akkauntlarni ko'rish
        await H.subs_accounts(make_callback("subs:acc"), h.db)
        assert "#1" in tg["edits"][-1]["text"] and "#2" in tg["edits"][-1]["text"]
        assert kb_data(tg["edits"][-1]["markup"])[:3] == [["sa:add"], ["sa:del:1"], ["sa:del:2"]]

        # kanal havolasi noto'g'ri
        await H.subs_start(make_callback("subs:start"), h.state, h.db)
        assert await h.state.get_state() == H.S.subs_link.state
        await H.subs_link(make_message("https://youtu.be/dQw4w9WgXcQ"), h.state, h.db)
        assert "Kanal havolasi kerak" in tg["answers"][-1]["text"]

        await H.subs_link(make_message("https://www.youtube.com/@MyChannel"), h.state, h.db)
        assert await h.state.get_state() == H.S.choose.state
        assert "faol akkauntlar: <b>2</b> ta" in tg["answers"][-1]["text"]
        data = await h.state.get_data()
        assert data["url"] == "https://www.youtube.com/@MyChannel" and data["target"] == "@mychannel"

        await H.subs_go(make_callback("subs:go"), h.state, h.db, h.cfg, h.mgr)
        job = await h.wait_job((await h.last_job())["id"])
        assert job["type"] == "subs" and job["target"] == "@mychannel"
        assert json.loads(job["params"]) == {"workers": 2, "count": 2}
        assert job["status"] == "done" and job["ok"] == 1 and job["failed"] == 1
        assert h.subs_jobs and h.subs_jobs[0]["url"] == "https://www.youtube.com/@MyChannel"

        # o'chirish
        await H.sa_del(make_callback("sa:del:1"), h.db)
        assert len(await h.db.list_accounts()) == 1
        await H.sa_clear(make_callback("sa:clear"), h.db)
        assert len(await h.db.list_accounts()) == 0
        assert (await h.db.count_accounts())["total"] == 0


async def test_subs_add_requires_file_or_text(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        await H.sa_add(make_callback("sa:add"), h.state)
        await H.subs_add_input(make_message(None), h.state, h.db, h.cfg)
        assert "Cookie faylini" in tg["answers"][-1]["text"]
        assert await h.state.get_state() == H.S.subs_add.state


# -------------------------------------------------------------------- settings
async def test_settings(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        await H.open_settings(make_callback("m:settings"), h.state, h.db, h.cfg)
        txt = tg["edits"][-1]["text"]
        assert "Workerlar" in txt and "<b>2</b> / 2" in txt and "<b>45</b> s" in txt
        markup = kb_data(tg["edits"][-1]["markup"])
        assert markup[0] == ["st:w:1", "st:w:2"]
        assert markup[1] == ["st:s:30", "st:s:45", "st:s:60", "st:s:90", "st:s:120"]

        await H.st_set(make_callback("st:w:1"), h.db, h.cfg)
        assert "<b>1</b> / 2" in tg["edits"][-1]["text"]
        await H.st_set(make_callback("st:w:9"), h.db, h.cfg)  # maks dan oshmaydi
        assert await h.db.get_setting("workers") == "2"
        await H.st_set(make_callback("st:s:60"), h.db, h.cfg)
        assert "<b>60</b> s" in tg["edits"][-1]["text"]
        await H.st_set(make_callback("st:s:5"), h.db, h.cfg)  # min 10
        assert await h.db.get_setting("watch_seconds") == "10"

        # yangi vazifaga sozlama qo'llanadi
        monkeypatch.setattr(yt, "fetch_video_info", lambda url: _async_return(("T", "A")))
        await H.open_views(make_callback("m:views"), h.state, h.db)
        await H.on_link(make_message("dQw4w9WgXcQ"), h.state, h.cfg)
        await H.views_count(make_callback("v:c:10"), h.state, h.db, h.cfg, h.mgr)
        job = await h.wait_job((await h.last_job())["id"])
        assert json.loads(job["params"]) == {"count": 10, "workers": 2, "watch_seconds": 10}


# ------------------------------------------------------------------------ jobs
async def test_job_cancel_queued_and_error_job(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        # muvaffaqiyatsiz engine — status 'error'
        h.fail_view = RuntimeError("Chromium ochilmadi")
        monkeypatch.setattr(yt, "fetch_video_info", lambda url: _async_return(("X", "A")))
        await H.open_views(make_callback("m:views"), h.state, h.db)
        await H.on_link(make_message("dQw4w9WgXcQ"), h.state, h.cfg)
        await H.views_count(make_callback("v:c:10"), h.state, h.db, h.cfg, h.mgr)
        jid = (await h.last_job())["id"]
        job = await h.wait_job(jid)
        assert job["status"] == "error" and "Chromium ochilmadi" in (job["error"] or "")
        final = h.bot.edits[-1]["text"]
        assert "❌ Xato" in final and "Chromium ochilmadi" in final

        # navbatdagi vazifani bekor qilish
        jid2 = await h.db.create_job("views", UID, CHAT, "https://youtu.be/x", "T", "x", {"count": 5})
        await h.db.update_job(jid2, message_id=77)
        assert await h.mgr.cancel(jid2) is True
        j2 = await h.db.get_job(jid2)
        assert j2["status"] == "cancelled" and j2["finished"]
        assert any("navbatdan bekor qilindi" in e["text"] and e["message_id"] == 77 for e in h.bot.edits)

        # mavjud bo'lmagan / allaqachon tugagan vazifa
        assert await h.mgr.cancel(jid) is False
        assert await h.mgr.cancel(99999) is False

        # jobs ro'yxati va bekor qilish callbacki
        await H.open_jobs(make_callback("m:jobs"), h.state, h.db)
        txt = tg["edits"][-1]["text"]
        assert f"#{jid}" in txt and f"#{jid2}" in txt
        await H.job_cancel(make_callback(f"j:cancel:{jid2}"), h.db, h.mgr)
        assert tg["cb"][-1]["alert"] is True  # faol emas


async def test_job_cancel_running(tmp_path, monkeypatch, tg):
    """Ishlayotgan vazifani bekor qilish cancel event ni o'rnatadi va status 'cancelled' bo'ladi."""
    async with Harness(tmp_path, monkeypatch, tg) as h:
        started = asyncio.Event()
        release = asyncio.Event()

        async def slow_views(job, ctx, progress, cancel):
            progress.note(workers=1, proxies=0)
            started.set()
            while not cancel.is_set():
                await asyncio.sleep(0.01)
            return {"ok": 0, "failed": 0, "reasons": {}}

        monkeypatch.setattr(jobs_mod.views, "run_view_job", slow_views)
        jid = await h.mgr.submit("views", UID, CHAT, "https://youtu.be/x", "T", "x", {"count": 5, "workers": 1})
        await asyncio.wait_for(started.wait(), 3)
        assert (await h.db.get_job(jid))["status"] == "running"
        assert await h.mgr.cancel(jid) is True
        job = await h.wait_job(jid)
        assert job["status"] == "cancelled"
        assert "Bekor qilindi" in h.bot.edits[-1]["text"]


async def test_job_ticker_updates_progress(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        release = asyncio.Event()
        got_first = asyncio.Event()

        async def slow_views(job, ctx, progress, cancel):
            progress.note(workers=1, proxies=3)
            await progress.record("ok")
            got_first.set()
            await release.wait()
            return {"ok": progress.ok, "failed": progress.failed, "reasons": dict(progress.reasons),
                    "workers": 1, "proxies": 3}

        monkeypatch.setattr(jobs_mod.views, "run_view_job", slow_views)
        jid = await h.mgr.submit("views", UID, CHAT, "https://youtu.be/x", "T", "x", {"count": 5, "workers": 1})
        await asyncio.wait_for(got_first.wait(), 3)
        # ticker 3 soniyada bir marta tahrirlaydi
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if any("1/5" in e["text"] and "✅ 1" in e["text"] for e in h.bot.edits):
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError("Progress yangilanmadi")
        release.set()
        job = await h.wait_job(jid)
        assert job["status"] == "done" and job["ok"] == 1


# ------------------------------------------------------------------------- SMM
async def test_smm_disabled_and_enabled(tmp_path, monkeypatch, tg):
    async with Harness(tmp_path, monkeypatch, tg) as h:
        await H.open_smm(make_callback("m:smm"), h.state, None)
        assert tg["cb"][-1]["alert"] is True
        assert len(tg["cb"]) == 1

        class FakeSMM:
            def __init__(self):
                self.orders = []

            async def balance(self):
                return {"balance": "10.5", "currency": "USD"}

            async def services(self):
                return [
                    {"service": 101, "name": "YouTube Subscribers (fast)", "min": 10, "max": 1000, "rate": "2.5"},
                    {"service": 202, "name": "YouTube Views", "min": 100, "max": 100000, "rate": "0.5"},
                ]

            async def add_order(self, service, link, qty):
                self.orders.append((service, link, qty))
                return 4321

            async def order_status(self, oid):
                return {"status": "Completed", "start_count": "5", "remains": "0", "charge": "0.25"}

        smm = FakeSMM()
        await H.open_smm(make_callback("m:smm"), h.state, smm)
        assert "10.5 USD" in tg["edits"][-1]["text"]

        await H.smm_search(make_callback("smm:search"), h.state, smm)
        await H.smm_search_input(make_message("subs"), h.state, smm)
        out = tg["answers"][-1]["text"]
        assert "101" in out and "YouTube Subscribers" in out and "202" not in out
        assert kb_data(tg["answers"][-1]["markup"])[0] == ["smm:svc:101"]

        await H.smm_pick_service(make_callback("smm:svc:101"), h.state, smm)
        assert await h.state.get_state() == H.S.smm_link.state
        await H.smm_link_input(make_message("https://www.youtube.com/@chan"), h.state)
        assert await h.state.get_state() == H.S.smm_qty.state
        await H.smm_qty_input(make_message("5"), h.state)  # min 10
        assert "Minimal miqdor: 10" in tg["answers"][-1]["text"]
        await H.smm_qty_input(make_message("2000"), h.state)  # max 1000
        assert "Maksimal miqdor: 1000" in tg["answers"][-1]["text"]
        await H.smm_qty_input(make_message("200"), h.state)
        assert await h.state.get_state() == H.S.choose.state
        assert "Taxminiy narx: <b>0.500</b>" in tg["answers"][-1]["text"]

        await H.smm_confirm(make_callback("smm:confirm"), h.state, smm)
        assert smm.orders == [(101, "https://www.youtube.com/@chan", 200)]
        assert "4321" in tg["edits"][-1]["text"]

        await H.smm_status(make_callback("smm:status"), h.state, smm)
        await H.smm_order_input(make_message("#4321"), h.state, smm)
        out = tg["answers"][-1]["text"]
        assert "Completed" in out and "4321" in out


async def test_smm_order_by_id_and_errors(tmp_path, monkeypatch, tg):
    from boosttube.smm import SMMError

    async with Harness(tmp_path, monkeypatch, tg) as h:
        class FailingSMM:
            async def services(self):
                raise SMMError("Provayder bilan aloqa xatosi (ConnectError)")

            async def add_order(self, *a):
                raise SMMError("Not enough funds")

            async def order_status(self, oid):
                raise SMMError("Incorrect order ID")

        smm = FailingSMM()
        await H.smm_order(make_callback("smm:order"), h.state, smm)
        await H.smm_service_input(make_message("abc"), h.state, smm)
        assert "butun son" in tg["answers"][-1]["text"]
        await H.smm_service_input(make_message("555"), h.state, smm)
        assert "555" in tg["answers"][-1]["text"]
        await H.smm_link_input(make_message("https://youtu.be/abc"), h.state)
        await H.smm_qty_input(make_message("100"), h.state)
        await H.smm_confirm(make_callback("smm:confirm"), h.state, smm)
        assert "Not enough funds" in tg["edits"][-1]["text"]

        await H.smm_status(make_callback("smm:status"), h.state, smm)
        await H.smm_order_input(make_message("x1"), h.state, smm)
        assert "butun son" in tg["answers"][-1]["text"]
        await H.smm_order_input(make_message("99"), h.state, smm)
        assert "Incorrect order ID" in tg["answers"][-1]["text"]

        await H.smm_search(make_callback("smm:search"), h.state, smm)
        await H.smm_search_input(make_message("views"), h.state, smm)
        assert "Provayder bilan aloqa xatosi" in tg["answers"][-1]["text"]
