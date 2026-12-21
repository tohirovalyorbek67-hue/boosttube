"""To'liq stack testi: Update -> Dispatcher -> AccessMiddleware -> handler -> JobManager -> FakeSession."""
import asyncio
import json
import time
from datetime import datetime

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.types import CallbackQuery, Chat, Message, Update, User

import bot as bot_module
from boosttube import jobs as jobs_mod
from boosttube import yt
from boosttube.config import Config
from boosttube.db import Database

OWNER = 555
STRANGER = 777


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []
        self._mid = 500

    async def close(self):
        pass

    async def stream_content(self, *a, **kw):  # pragma: no cover
        yield b""

    async def make_request(self, bot, method, timeout=None):
        name = type(method).__name__
        self.calls.append((name, method))
        if name == "GetMe":
            return User(id=8818906093, is_bot=True, first_name="naknak", username="nakrutyangi_bot")
        if name == "SendMessage":
            self._mid += 1
            return Message(
                message_id=self._mid, date=datetime.now(),
                chat=Chat(id=method.chat_id, type="private"), text=method.text,
            )
        if name == "EditMessageText":
            return True
        return True

    def of(self, name):
        return [m for n, m in self.calls if n == name]

    def last_text(self, name):
        items = self.of(name)
        return getattr(items[-1], "text", "") if items else ""


class FakeBrowser:
    def __init__(self):
        self.ready = False
        self.closed = False
        self.launches = 0

    async def ensure_ready(self):
        self.ready = True

    async def launch(self):
        self.launches += 1
        return self

    async def close(self):
        self.closed = True


def private_chat(uid):
    return Chat(id=uid, type="private")


def user_msg(uid, text, message_id=1):
    return Message(
        message_id=message_id, date=datetime.now(), chat=private_chat(uid),
        from_user=User(id=uid, is_bot=False, first_name="Ali"), text=text,
    )


def callback(uid, data, message_id=10):
    return CallbackQuery(
        id="cb1", from_user=User(id=uid, is_bot=False, first_name="Ali"),
        chat_instance="ci", data=data,
        message=Message(
            message_id=message_id, date=datetime.now(), chat=private_chat(uid), text="menu",
        ),
    )


async def wait_job(db, jid, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = await db.get_job(jid)
        if job["status"] in ("done", "error", "cancelled"):
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("Vazifa tugamadi")


async def test_full_stack_owner_flow(tmp_path, monkeypatch):
    cfg = Config(bot_token="123456:TEST", owner_ids={OWNER}, data_dir=tmp_path, max_workers=2)
    db = Database(tmp_path / "e2e.db")
    await db.init()
    browser = FakeBrowser()
    seen = []

    async def fake_views(job, ctx, progress, cancel):
        seen.append(job)
        progress.note(workers=1, proxies=0)
        await progress.record("ok")
        await progress.record("ok")
        await progress.record("timeout")
        return {"ok": progress.ok, "failed": progress.failed, "reasons": dict(progress.reasons),
                "workers": 1, "proxies": 0}

    monkeypatch.setattr(jobs_mod.views, "run_view_job", fake_views)
    monkeypatch.setattr(yt, "fetch_video_info", lambda url: _async(("E2E <Video>", "Author")))

    bot, dp, mgr = bot_module.build_dispatcher(cfg, db, browser, None)
    session = FakeSession()
    bot.session = session
    await dp.emit_startup()
    await asyncio.sleep(0.05)
    assert browser.ready is True
    assert dp["db"] is db and dp["cfg"] is cfg and dp["mgr"] is mgr

    # 1) /start — egasi menyu oladi
    await dp.feed_update(bot, Update(update_id=1, message=user_msg(OWNER, "/start")))
    texts = [m.text for m in session.of("SendMessage")]
    assert any("Salom, <b>Ali</b>" in t and "BoostTube" in t for t in texts)
    from aiogram.client.default import Default

    def resolved(value):
        return bot.default[value.name] if isinstance(value, Default) else value

    start_msg = session.of("SendMessage")[-1]
    assert resolved(start_msg.parse_mode) == "HTML"
    assert resolved(start_msg.disable_web_page_preview) is True
    assert start_msg.chat_id == OWNER
    assert start_msg.reply_markup is not None

    # 2) m:views callback — xabar tahrirlanadi
    await dp.feed_update(bot, Update(update_id=2, callback_query=callback(OWNER, "m:views")))
    edit = session.of("EditMessageText")[-1]
    assert edit.chat_id == OWNER and edit.message_id == 10
    assert "Ko'rishlar" in edit.text and "Proksi yo'q" in edit.text

    # 3) havola yuborish — variantlar
    await dp.feed_update(bot, Update(update_id=3, message=user_msg(OWNER, "https://youtu.be/dQw4w9WgXcQ", 2)))
    ans = session.of("SendMessage")[-1]
    assert "E2E &lt;Video&gt;" in ans.text
    data = [[b.callback_data for b in row] for row in ans.reply_markup.inline_keyboard]
    assert data[0] == ["v:c:10", "v:c:25", "v:c:50", "v:c:100"]

    # 4) v:c:25 — vazifa yaratiladi va bajariladi
    await dp.feed_update(bot, Update(update_id=4, callback_query=callback(OWNER, "v:c:25")))
    jobs = await db.list_jobs(1)
    job = await wait_job(db, jobs[0]["id"])
    assert job["status"] == "done" and job["ok"] == 2 and job["failed"] == 1
    assert json.loads(job["params"]) == {"count": 25, "workers": 2, "watch_seconds": 45}
    assert len(seen) == 1 and seen[0]["url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    final = session.last_text("EditMessageText")
    assert "✅ Tugadi" in final and "Muvaffaqiyatli: <b>2</b>" in final and "Sahifa yuklanmadi" in final
    assert any("Vazifa #" in m.text and "navbatga qo'yildi" in m.text for m in session.of("SendMessage"))

    # 5) /menu va /id
    await dp.feed_update(bot, Update(update_id=5, message=user_msg(OWNER, "/menu", 3)))
    assert "BoostTube" in session.last_text("SendMessage")
    await dp.feed_update(bot, Update(update_id=6, message=user_msg(OWNER, "/id", 4)))
    assert str(OWNER) in session.last_text("SendMessage")

    # 6) notanish matn — fallback
    await dp.feed_update(bot, Update(update_id=7, message=user_msg(OWNER, "salom", 5)))
    assert "Tushunmadim" in session.last_text("SendMessage")

    # 7) begona foydalanuvchi — ruxsat yo'q, ID si ko'rsatiladi
    n_before = len(session.of("SendMessage"))
    await dp.feed_update(bot, Update(update_id=8, message=user_msg(STRANGER, "/start")))
    msgs = session.of("SendMessage")
    assert len(msgs) == n_before + 1
    assert "Ruxsat yo'q" in msgs[-1].text and str(STRANGER) in msgs[-1].text
    # begona callback — javob oladi, menyu ochilmaydi
    await dp.feed_update(bot, Update(update_id=9, callback_query=callback(STRANGER, "m:views")))
    assert session.of("AnswerCallbackQuery")[-1].show_alert is False
    assert session.of("AnswerCallbackQuery")[-1].text == "⛔️ Ruxsat yo'q"

    # 8) bot buyruqlari o'rnatilmagan (bu run_polling da), lekin shutdown toza ishlaydi
    await dp.emit_shutdown()
    assert browser.closed is True
    assert mgr._task is None


async def test_full_stack_auto_claim_when_no_owner(tmp_path, monkeypatch):
    """OWNER_ID bo'sh bo'lsa — birinchi /start yozgan foydalanuvchi egasi bo'ladi."""
    cfg = Config(bot_token="123456:TEST", owner_ids=set(), data_dir=tmp_path, allow_claim=True)
    db = Database(tmp_path / "e2e.db")
    await db.init()
    browser = FakeBrowser()

    async def noop_engine(job, ctx, progress, cancel):  # pragma: no cover
        return {}

    monkeypatch.setattr(jobs_mod.views, "run_view_job", noop_engine)
    bot, dp, mgr = bot_module.build_dispatcher(cfg, db, browser, None)
    session = FakeSession()
    bot.session = session
    await dp.emit_startup()

    await dp.feed_update(bot, Update(update_id=1, message=user_msg(4242, "/start")))
    txt = session.last_text("SendMessage")
    assert "Salom" in txt and "egasi sifatida qayd etildingiz" in txt and "4242" in txt
    assert await db.get_owner_id() == 4242

    # ikkinchi foydalanuvchi kira olmaydi
    await dp.feed_update(bot, Update(update_id=2, message=user_msg(4243, "/start")))
    assert "Ruxsat yo'q" in session.last_text("SendMessage") and "4243" in session.last_text("SendMessage")

    # egasi endi menyudan foydalanadi
    await dp.feed_update(bot, Update(update_id=3, callback_query=callback(4242, "m:help")))
    assert "Yordam" in session.last_text("EditMessageText")

    await dp.emit_shutdown()


async def _async(value):
    return value
