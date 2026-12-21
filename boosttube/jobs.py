"""Vazifalar navbati (JobManager) va jarayon hisoblagichi (JobProgress)."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import Counter
from contextlib import suppress

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import LinkPreviewOptions

from . import keyboards, texts
from .engine import subs, views

log = logging.getLogger(__name__)


def _loads(raw) -> dict:
    try:
        v = json.loads(raw or "{}")
        return v if isinstance(v, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


class JobProgress:
    def __init__(self):
        self.ok = 0
        self.failed = 0
        self.reasons = Counter()
        self.workers = 0
        self.proxies = 0
        self.started = time.time()
        self.dirty = False

    def note(self, workers: int = 0, proxies: int = 0) -> None:
        self.workers = workers
        self.proxies = proxies
        self.dirty = True

    async def record(self, reason: str) -> None:
        if reason == "ok":
            self.ok += 1
        else:
            self.failed += 1
            self.reasons[reason] += 1
        self.dirty = True


class JobManager:
    def __init__(self, db, ctx, bot):
        self.db = db
        self.ctx = ctx
        self.bot = bot
        self.queue: asyncio.Queue = asyncio.Queue()
        self._task = None
        self._current_id = None
        self._cancel = None
        self._progress = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="boosttube-jobs")

    async def stop(self) -> None:
        if self._task is not None:
            if self._cancel is not None:
                self._cancel.set()
            self._task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None

    def current(self):
        return self._current_id

    async def submit(self, type_: str, user_id: int, chat_id: int, url: str,
                     title: str, target: str, params: dict) -> int:
        params = params or {}
        jid = await self.db.create_job(
            type_=type_, user_id=user_id, chat_id=chat_id, url=url,
            title=title or "", target=target or "", params=params,
        )
        job = await self.db.get_job(jid)
        job["params"] = _loads(job.get("params"))
        try:
            msg = await self.bot.send_message(chat_id, texts.job_queued_text(job), reply_markup=keyboards.cancel_job(jid))
            await self.db.update_job(jid, message_id=msg.message_id)
        except Exception:  # noqa: BLE001
            log.exception("Vazifa xabari yuborilmadi")
        await self.queue.put(jid)
        return jid

    async def cancel(self, jid: int) -> bool:
        if self._current_id == jid and self._cancel is not None:
            self._cancel.set()
            return True
        job = await self.db.get_job(jid)
        if job and job["status"] == "queued":
            await self.db.update_job(jid, status="cancelled", finished=time.time())
            job["status"] = "cancelled"
            job["params"] = _loads(job.get("params"))
            await self._safe_edit_job(job, "⏹ <b>Vazifa navbatdan bekor qilindi.</b>", None)
            return True
        return False

    async def _loop(self) -> None:
        while True:
            jid = await self.queue.get()
            try:
                await self._run(jid)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("Vazifa #%s bajarilishida xato", jid)

    async def _run(self, jid: int) -> None:
        job = await self.db.get_job(jid)
        if not job or job["status"] != "queued":
            return
        job["params"] = _loads(job.get("params"))
        started = time.time()
        await self.db.update_job(jid, status="running", started=started)
        job["status"] = "running"
        job["started"] = started

        p = JobProgress()
        p.started = started
        self._current_id = jid
        self._cancel = asyncio.Event()
        self._progress = p
        await self._safe_edit_job(job, texts.job_progress_text(job, p), keyboards.cancel_job(jid))

        ticker = asyncio.create_task(self._ticker(jid))
        status = "done"
        summary: dict = {}
        try:
            if job["type"] in ("views", "watch", "live"):
                summary = await views.run_view_job(job, self.ctx, p, self._cancel)
            elif job["type"] == "subs":
                summary = await subs.run_subs_job(job, self.ctx, p, self._cancel)
            else:
                summary = {"error": f"Noma'lum vazifa turi: {job['type']}"}
                status = "error"
            if self._cancel.is_set():
                status = "cancelled"
        except asyncio.CancelledError:
            status = "cancelled"
            summary = {"ok": p.ok, "failed": p.failed, "reasons": dict(p.reasons)}
        except Exception as ex:  # noqa: BLE001
            log.exception("Vazifa #%s xatosi", jid)
            status = "error"
            summary = {"ok": p.ok, "failed": p.failed, "reasons": dict(p.reasons), "error": str(ex)}
        finally:
            ticker.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await ticker

        final = {
            "ok": int(summary.get("ok", p.ok) or 0),
            "failed": int(summary.get("failed", p.failed) or 0),
            "reasons": summary.get("reasons", dict(p.reasons)) or {},
        }
        if summary.get("error"):
            final["error"] = summary["error"]
        finished = time.time()
        await self.db.update_job(
            jid, status=status, ok=final["ok"], failed=final["failed"],
            done=final["ok"] + final["failed"], finished=finished,
            result=json.dumps(final, ensure_ascii=False), error=summary.get("error"),
        )
        job["status"] = status
        job["finished"] = finished
        await self._safe_edit_job(job, texts.job_final_text(job, final, status), None)

        self._current_id = None
        self._cancel = None
        self._progress = None

    async def _ticker(self, jid: int) -> None:
        while True:
            await asyncio.sleep(3.0)
            if self._current_id != jid or self._progress is None:
                return
            p = self._progress
            job = await self.db.get_job(jid)
            if job is None:
                return
            job["params"] = _loads(job.get("params"))
            if p.dirty:
                p.dirty = False
                await self.db.update_job(jid, done=p.ok + p.failed, ok=p.ok, failed=p.failed)
            await self._safe_edit_job(job, texts.job_progress_text(job, p), keyboards.cancel_job(jid))

    async def _safe_edit_job(self, job: dict, text: str, reply_markup) -> None:
        chat_id = job.get("chat_id")
        message_id = job.get("message_id")
        if not chat_id or not message_id:
            return
        try:
            await self.bot.edit_message_text(
                text=text, chat_id=chat_id, message_id=message_id, reply_markup=reply_markup,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        except TelegramBadRequest as ex:
            if "not modified" not in str(ex).lower():
                log.debug("Xabar tahrirlanmadi: %s", ex)
        except Exception:  # noqa: BLE001
            log.debug("Xabarni tahrirlab bo'lmadi", exc_info=True)
