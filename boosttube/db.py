"""SQLite (aiosqlite) orqali saqlash: proksilar, vazifalar, akkauntlar, sozlamalar."""
from __future__ import annotations

import json
import time
from typing import Any, Iterable, Optional

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS proxies(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  scheme TEXT NOT NULL,
  host TEXT NOT NULL,
  port INTEGER NOT NULL,
  username TEXT,
  password TEXT,
  status TEXT NOT NULL DEFAULT 'unknown',
  latency_ms INTEGER,
  ip TEXT,
  fail_count INTEGER NOT NULL DEFAULT 0,
  ok_count INTEGER NOT NULL DEFAULT 0,
  uses INTEGER NOT NULL DEFAULT 0,
  last_checked REAL,
  created REAL NOT NULL,
  UNIQUE(scheme, host, port, username)
);
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  type TEXT NOT NULL,
  user_id INTEGER,
  chat_id INTEGER,
  message_id INTEGER,
  target TEXT,
  url TEXT,
  title TEXT,
  params TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'queued',
  done INTEGER NOT NULL DEFAULT 0,
  ok INTEGER NOT NULL DEFAULT 0,
  failed INTEGER NOT NULL DEFAULT 0,
  result TEXT,
  error TEXT,
  created REAL NOT NULL,
  started REAL,
  finished REAL
);
CREATE TABLE IF NOT EXISTS accounts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  label TEXT,
  file TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  last_used REAL,
  created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS subs_log(
  account_id INTEGER NOT NULL,
  channel TEXT NOT NULL,
  created REAL NOT NULL,
  PRIMARY KEY(account_id, channel)
);
CREATE TABLE IF NOT EXISTS settings(
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""

JOB_UPDATABLE = {
    "status", "done", "ok", "failed", "result", "error",
    "started", "finished", "message_id", "chat_id", "params",
}


def _d(row: Optional[aiosqlite.Row]) -> Optional[dict]:
    return dict(row) if row is not None else None


class Database:
    def __init__(self, path):
        self.path = str(path)
        self._conn: Optional[aiosqlite.Connection] = None

    async def init(self) -> None:
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    # ------------------------------------------------------------------ proxies
    async def add_proxies(self, proxies: Iterable[dict]) -> tuple:
        """proxies: [{scheme, host, port, username, password}]. (qo'shildi, takror)"""
        added = 0
        skipped = 0
        now = time.time()
        for p in proxies:
            try:
                cur = await self._conn.execute(
                    "INSERT OR IGNORE INTO proxies(scheme, host, port, username, password, status, created) "
                    "VALUES(?,?,?,?,?, 'unknown', ?)",
                    # username NULL bo'lsa UNIQUE cheklovi takrorlarni ushlamaydi — bo'sh satr saqlaymiz
                    (p["scheme"], p["host"], int(p["port"]), p.get("username") or "", p.get("password") or "", now),
                )
                if cur.rowcount:
                    added += 1
                else:
                    skipped += 1
            except Exception:
                skipped += 1
        await self._conn.commit()
        return added, skipped

    async def list_proxies(self, status: Optional[str] = None) -> list:
        if status:
            cur = await self._conn.execute(
                "SELECT * FROM proxies WHERE status = ? ORDER BY id", (status,)
            )
        else:
            cur = await self._conn.execute("SELECT * FROM proxies ORDER BY id")
        rows = await cur.fetchall()
        await cur.close()
        return [dict(r) for r in rows]

    async def get_pool_proxies(self) -> list:
        cur = await self._conn.execute(
            "SELECT * FROM proxies WHERE status IN ('ok','unknown') ORDER BY id"
        )
        rows = await cur.fetchall()
        await cur.close()
        return [dict(r) for r in rows]

    async def proxy_counts(self) -> dict:
        out = {"total": 0, "ok": 0, "unknown": 0, "dead": 0}
        cur = await self._conn.execute("SELECT status, COUNT(*) AS n FROM proxies GROUP BY status")
        rows = await cur.fetchall()
        await cur.close()
        for r in rows:
            out[r["status"]] = r["n"]
            out["total"] += r["n"]
        return out

    async def proxy_ok(self, pid: int) -> None:
        await self._conn.execute(
            "UPDATE proxies SET ok_count = ok_count + 1, fail_count = 0, uses = uses + 1, "
            "status = 'ok' WHERE id = ?",
            (pid,),
        )
        await self._conn.commit()

    async def proxy_fail(self, pid: int, dead: bool = False) -> None:
        if dead:
            sql = (
                "UPDATE proxies SET fail_count = fail_count + 1, uses = uses + 1, status = 'dead' "
                "WHERE id = ?"
            )
            args: tuple = (pid,)
        else:
            sql = (
                "UPDATE proxies SET fail_count = fail_count + 1, uses = uses + 1, "
                "status = CASE WHEN fail_count + 1 >= 3 THEN 'dead' ELSE status END WHERE id = ?"
            )
            args = (pid,)
        await self._conn.execute(sql, args)
        await self._conn.commit()

    async def set_proxy_test(self, pid: int, ok: bool, latency_ms: Optional[int] = None, ip: Optional[str] = None) -> None:
        now = time.time()
        if ok:
            await self._conn.execute(
                "UPDATE proxies SET status='ok', latency_ms=?, ip=?, fail_count=0, last_checked=? WHERE id=?",
                (latency_ms, ip, now, pid),
            )
        else:
            await self._conn.execute(
                "UPDATE proxies SET status='dead', latency_ms=NULL, ip=NULL, fail_count=fail_count+1, "
                "last_checked=? WHERE id=?",
                (now, pid),
            )
        await self._conn.commit()

    async def reset_dead_proxies(self) -> int:
        cur = await self._conn.execute(
            "UPDATE proxies SET status='unknown', fail_count=0 WHERE status='dead'"
        )
        await self._conn.commit()
        return cur.rowcount or 0

    async def delete_dead_proxies(self) -> int:
        cur = await self._conn.execute("DELETE FROM proxies WHERE status='dead'")
        await self._conn.commit()
        return cur.rowcount or 0

    async def delete_all_proxies(self) -> int:
        cur = await self._conn.execute("DELETE FROM proxies")
        await self._conn.commit()
        return cur.rowcount or 0

    # --------------------------------------------------------------------- jobs
    async def create_job(self, type_: str, user_id: int, chat_id: int, url: str,
                         title: str, target: str, params: dict) -> int:
        cur = await self._conn.execute(
            "INSERT INTO jobs(type, user_id, chat_id, url, title, target, params, status, created) "
            "VALUES(?,?,?,?,?,?,?, 'queued', ?)",
            (type_, user_id, chat_id, url, title or "", target or "", json.dumps(params or {}, ensure_ascii=False), time.time()),
        )
        await self._conn.commit()
        return int(cur.lastrowid)

    async def get_job(self, job_id: int) -> Optional[dict]:
        cur = await self._conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
        row = await cur.fetchone()
        await cur.close()
        return _d(row)

    async def update_job(self, job_id: int, **fields: Any) -> None:
        keys = [k for k in fields if k in JOB_UPDATABLE]
        if not keys:
            return
        sets = ", ".join(f"{k} = ?" for k in keys)
        args = [fields[k] for k in keys] + [job_id]
        await self._conn.execute(f"UPDATE jobs SET {sets} WHERE id = ?", args)
        await self._conn.commit()

    async def list_jobs(self, limit: int = 10) -> list:
        cur = await self._conn.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,))
        rows = await cur.fetchall()
        await cur.close()
        return [dict(r) for r in rows]

    async def active_jobs(self) -> list:
        cur = await self._conn.execute(
            "SELECT * FROM jobs WHERE status IN ('queued','running') ORDER BY id"
        )
        rows = await cur.fetchall()
        await cur.close()
        return [dict(r) for r in rows]

    async def mark_interrupted_jobs(self) -> int:
        cur = await self._conn.execute(
            "UPDATE jobs SET status='error', error='Bot qayta ishga tushdi', finished=? "
            "WHERE status IN ('queued','running')",
            (time.time(),),
        )
        await self._conn.commit()
        return cur.rowcount or 0

    # ----------------------------------------------------------------- accounts
    async def add_account(self, label: str, file: str) -> int:
        cur = await self._conn.execute(
            "INSERT INTO accounts(label, file, status, created) VALUES(?,?, 'active', ?)",
            (label, file, time.time()),
        )
        await self._conn.commit()
        return int(cur.lastrowid)

    async def list_accounts(self, active_only: bool = False) -> list:
        if active_only:
            cur = await self._conn.execute("SELECT * FROM accounts WHERE status='active' ORDER BY id")
        else:
            cur = await self._conn.execute("SELECT * FROM accounts ORDER BY id")
        rows = await cur.fetchall()
        await cur.close()
        return [dict(r) for r in rows]

    async def count_accounts(self) -> dict:
        out = {"total": 0, "active": 0, "invalid": 0}
        cur = await self._conn.execute("SELECT status, COUNT(*) AS n FROM accounts GROUP BY status")
        rows = await cur.fetchall()
        await cur.close()
        for r in rows:
            out[r["status"]] = r["n"]
            out["total"] += r["n"]
        return out

    async def delete_account(self, account_id: int) -> Optional[str]:
        cur = await self._conn.execute("SELECT file FROM accounts WHERE id = ?", (account_id,))
        row = await cur.fetchone()
        if row is None:
            return None
        await self._conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
        await self._conn.execute("DELETE FROM subs_log WHERE account_id = ?", (account_id,))
        await self._conn.commit()
        return row["file"]

    async def delete_all_accounts(self) -> list:
        rows = await self.list_accounts()
        await self._conn.execute("DELETE FROM accounts")
        await self._conn.execute("DELETE FROM subs_log")
        await self._conn.commit()
        return [r["file"] for r in rows]

    async def mark_account_used(self, account_id: int, status: Optional[str] = None) -> None:
        if status:
            await self._conn.execute(
                "UPDATE accounts SET last_used = ?, status = ? WHERE id = ?",
                (time.time(), status, account_id),
            )
        else:
            await self._conn.execute(
                "UPDATE accounts SET last_used = ? WHERE id = ?", (time.time(), account_id)
            )
        await self._conn.commit()

    async def subs_seen(self, channel: str) -> set:
        cur = await self._conn.execute("SELECT account_id FROM subs_log WHERE channel = ?", (channel,))
        rows = await cur.fetchall()
        await cur.close()
        return {r["account_id"] for r in rows}

    async def add_subs_log(self, account_id: int, channel: str) -> None:
        await self._conn.execute(
            "INSERT OR IGNORE INTO subs_log(account_id, channel, created) VALUES(?,?,?)",
            (account_id, channel, time.time()),
        )
        await self._conn.commit()

    # --------------------------------------------------------------- owner (claim)
    async def get_owner_id(self):
        """DB da saqlangan egasi ID si (bo'lmasa None)."""
        v = await self.get_setting("owner_id")
        return int(v) if v and str(v).isdigit() else None

    async def claim_owner(self, uid: int) -> int:
        """Birinchi foydalanuvchini egasi qilib yozadi (allaqachon bo'lsa — o'shani qaytaradi)."""
        await self._conn.execute(
            "INSERT OR IGNORE INTO settings(key, value) VALUES('owner_id', ?)", (str(int(uid)),)
        )
        await self._conn.commit()
        return int(await self.get_setting("owner_id") or 0)

    # ----------------------------------------------------------------- settings
    async def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        cur = await self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = await cur.fetchone()
        await cur.close()
        return row["value"] if row is not None else default

    async def set_setting(self, key: str, value: Any) -> None:
        await self._conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )
        await self._conn.commit()
