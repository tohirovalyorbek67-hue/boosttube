"""AccessMiddleware va egasi (claim) mantiqi testlari."""
import asyncio
from datetime import datetime

import pytest
from aiogram.types import CallbackQuery, Chat, Message, User

from bot import AccessMiddleware
from boosttube.db import Database


def make_message(uid: int, text: str = "/start", chat_type: str = "private") -> Message:
    chat_id = uid if chat_type == "private" else -100123
    return Message(
        message_id=1,
        date=datetime.now(),
        chat=Chat(id=chat_id, type=chat_type),
        from_user=User(id=uid, is_bot=False, first_name="Test"),
        text=text,
    )


def make_callback(uid: int, data: str = "m:menu") -> CallbackQuery:
    return CallbackQuery(
        id="1",
        from_user=User(id=uid, is_bot=False, first_name="Test"),
        chat_instance="x",
        data=data,
        message=make_message(uid, text="x"),
    )


@pytest.fixture
def answers(monkeypatch):
    sent = []

    async def fake_answer(self, text=None, **kw):
        sent.append(text)
        return self

    async def fake_cb_answer(self, text=None, **kw):
        sent.append(("cb", text, kw.get("show_alert")))
        return True

    monkeypatch.setattr(Message, "answer", fake_answer)
    monkeypatch.setattr(CallbackQuery, "answer", fake_cb_answer)
    return sent


async def test_env_owner_allowed_and_others_denied(tmp_path, answers):
    db = Database(tmp_path / "t.db")
    await db.init()
    mw = AccessMiddleware({10}, db=db)
    called = []

    async def handler(event, data):
        called.append(1)
        return "ok"

    assert await mw(handler, make_message(10), {}) == "ok"
    assert await mw(handler, make_message(20), {}) is None
    assert len(called) == 1
    assert len(answers) == 1 and "20" in answers[0] and "Ruxsat yo'q" in answers[0]
    # env owner bor — claim bo'lmaydi
    assert await db.get_owner_id() is None
    # callback rad etiladi
    assert await mw(handler, make_callback(20), {}) is None
    assert answers[-1] == ("cb", "⛔️ Ruxsat yo'q", False)
    # oddiy matn (buyruq emas) javob olmaydi
    n = len(answers)
    assert await mw(handler, make_message(20, text="salom"), {}) is None
    assert len(answers) == n
    await db.close()


async def test_first_private_user_claims_ownership(tmp_path, answers):
    db = Database(tmp_path / "t.db")
    await db.init()
    mw = AccessMiddleware(set(), db=db, allow_claim=True)
    called = []

    async def handler(event, data):
        called.append(event.from_user.id)
        return "ok"

    # guruhdagi xabar claim qilmaydi
    assert await mw(handler, make_message(5, chat_type="supergroup"), {}) is None
    assert await db.get_owner_id() is None

    # /start bo'lmagan xabar ham claim qilmaydi
    assert await mw(handler, make_message(5, text="salom"), {}) is None
    assert await db.get_owner_id() is None
    assert called == []

    # shaxsiy chatda birinchi /start yozgan foydalanuvchi egasi bo'ladi
    data = {}
    assert await mw(handler, make_message(5), data) == "ok"
    assert data.get("just_claimed") is True
    assert await db.get_owner_id() == 5
    assert called == [5]

    # keyingi /start da just_claimed yo'q
    data2 = {}
    assert await mw(handler, make_message(5), data2) == "ok"
    assert "just_claimed" not in data2
    assert called == [5, 5]

    # ikkinchi foydalanuvchi rad etiladi
    assert await mw(handler, make_message(6), {}) is None
    assert "6" in answers[-1]
    assert called == [5, 5]

    # yangi middleware (qayta ishga tushgandan keyin) DB dagi egasini taniydi
    mw2 = AccessMiddleware(set(), db=db, allow_claim=True)
    assert await mw2(handler, make_message(5, text="salom"), {}) == "ok"
    assert await mw2(handler, make_callback(5), {}) == "ok"
    assert await mw2(handler, make_callback(6), {}) is None
    assert called == [5, 5, 5, 5]

    # env owner qo'shilsa — ikkalasi ham ishlaydi
    mw3 = AccessMiddleware({99}, db=db)
    assert await mw3(handler, make_message(5), {}) == "ok"
    assert await mw3(handler, make_message(99), {}) == "ok"
    assert called == [5, 5, 5, 5, 5, 99]
    await db.close()


async def test_claim_disabled(tmp_path, answers):
    db = Database(tmp_path / "t.db")
    await db.init()
    mw = AccessMiddleware(set(), db=db, allow_claim=False)

    async def handler(event, data):
        return "ok"

    assert await mw(handler, make_message(5), {}) is None
    assert await db.get_owner_id() is None
    assert "5" in answers[-1]
    await db.close()


async def test_concurrent_claim_only_one_winner(tmp_path, answers):
    db = Database(tmp_path / "t.db")
    await db.init()
    mw = AccessMiddleware(set(), db=db, allow_claim=True)

    async def handler(event, data):
        return event.from_user.id

    results = await asyncio.gather(*[mw(handler, make_message(uid), {}) for uid in range(100, 110)])
    winners = [r for r in results if r is not None]
    assert len(winners) == 1
    assert await db.get_owner_id() == winners[0]
    await db.close()
