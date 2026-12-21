"""Webhook rejimi (Render uchun) aiohttp serverining ishlashini tekshirish."""
import asyncio
import socket

import httpx
import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.types import WebhookInfo

from bot import run_polling, run_webhook
from boosttube.config import Config


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


async def test_webhook_server_health_and_secret():
    port = free_port()
    cfg = Config(
        bot_token="123456:TESTTOKEN", public_url=f"http://127.0.0.1:{port}", port=port,
        webhook_secret="s3cret",
    )
    bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    called = {}

    async def fake_set_webhook(self, url, **kw):
        called["url"] = url
        called["kw"] = kw
        return True

    bot.set_webhook = fake_set_webhook.__get__(bot, Bot)
    update_seen = []

    @dp.update.outer_middleware()
    async def spy(handler, event, data):
        update_seen.append(event)
        return None

    @dp.message()
    async def dummy(msg):
        return None

    task = asyncio.create_task(run_webhook(cfg, bot, dp))
    try:
        base = f"http://127.0.0.1:{port}"
        async with httpx.AsyncClient(timeout=3.0) as client:
            for _ in range(60):
                try:
                    r = await client.get(f"{base}/health")
                    break
                except httpx.TransportError:
                    await asyncio.sleep(0.1)
            else:
                raise AssertionError("Server ko'tarilmadi")
            assert r.status_code == 200 and r.text == "BoostTube OK"
            r2 = await client.get(f"{base}/")
            assert r2.status_code == 200

            # noto'g'ri secret bilan yuborilgan update rad etiladi
            r3 = await client.post(
                f"{base}/webhook", json={"update_id": 1},
                headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
            )
            assert r3.status_code == 401
            await asyncio.sleep(0.2)
            assert update_seen == []

        assert called["url"] == f"{base}/webhook"
        assert called["kw"]["secret_token"] == "s3cret"
        assert "message" in called["kw"]["allowed_updates"]
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await bot.session.close()


class PollSession(BaseSession):
    def __init__(self, webhook_url=""):
        super().__init__()
        self.webhook_url = webhook_url
        self.calls = []

    async def close(self):
        pass

    async def stream_content(self, *a, **kw):  # pragma: no cover
        yield b""

    async def make_request(self, bot, method, timeout=None):
        name = type(method).__name__
        self.calls.append(name)
        if name == "GetWebhookInfo":
            return WebhookInfo(
                url=self.webhook_url, has_custom_certificate=False,
                pending_update_count=0, max_connections=None,
            )
        return True


async def test_polling_does_not_delete_active_webhook(monkeypatch):
    cfg = Config(bot_token="123456:TEST")
    bot = Bot(cfg.bot_token)
    session = PollSession(webhook_url="https://boosttube.onrender.com/webhook")
    bot.session = session
    dp = Dispatcher()

    with pytest.raises(SystemExit):
        await run_polling(cfg, bot, dp)
    assert session.calls == ["GetWebhookInfo"]  # webhook o'chirilmadi

    # FORCE_POLLING=1 bo'lsa — eski webhook o'chiriladi va polling boshlanadi
    cfg.force_polling = True
    session.calls.clear()
    polled = []

    async def fake_start_polling(self, bot, **kw):
        polled.append(kw)

    monkeypatch.setattr(Dispatcher, "start_polling", fake_start_polling)
    await run_polling(cfg, bot, dp)
    assert session.calls == ["GetWebhookInfo", "DeleteWebhook", "SetMyCommands"]
    assert len(polled) == 1 and "allowed_updates" in polled[0]

    # webhook bo'lmasa — DeleteWebhook chaqirilmaydi
    session2 = PollSession(webhook_url="")
    bot.session = session2
    cfg.force_polling = False
    await run_polling(cfg, bot, dp)
    assert session2.calls == ["GetWebhookInfo", "SetMyCommands"]
    await bot.session.close()
