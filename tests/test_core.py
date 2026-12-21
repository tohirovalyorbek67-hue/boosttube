"""Asosiy modullar uchun unit testlar (tarmoq talab qilmaydi)."""
import json
import time

import pytest

from boosttube import cookies, keyboards, texts, yt
from boosttube.db import Database
from boosttube.engine.proxy import Proxy, ProxyPool, parse_many, parse_proxy_line, row_to_proxy
from boosttube.smm import SMMClient, SMMError


# ------------------------------------------------------------------ yt parsing
@pytest.mark.parametrize(
    "text,kind,vid",
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "video", "dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ", "video", "dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ?si=abc&t=12", "video", "dQw4w9WgXcQ"),
        ("youtube.com/watch?v=dQw4w9WgXcQ&list=PL123", "video", "dQw4w9WgXcQ"),
        ("https://m.youtube.com/watch?v=dQw4w9WgXcQ", "video", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/shorts/abcdefghijk", "shorts", "abcdefghijk"),
        ("https://www.youtube.com/live/abcdefghijk?feature=share", "live", "abcdefghijk"),
        ("https://www.youtube.com/embed/dQw4w9WgXcQ", "video", "dQw4w9WgXcQ"),
        ("dQw4w9WgXcQ", "video", "dQw4w9WgXcQ"),
        ("  <https://youtu.be/dQw4w9WgXcQ>  ", "video", "dQw4w9WgXcQ"),
    ],
)
def test_parse_youtube_videos(text, kind, vid):
    p = yt.parse_youtube(text)
    assert p is not None
    assert p["kind"] == kind
    assert p["id"] == vid
    if kind == "shorts":
        assert p["url"] == f"https://www.youtube.com/shorts/{vid}"
    else:
        assert p["url"] == f"https://www.youtube.com/watch?v={vid}"


@pytest.mark.parametrize(
    "text",
    [
        "https://www.youtube.com/@MrBeast",
        "https://www.youtube.com/@mrbeast/videos",
        "https://www.youtube.com/channel/UCX6OQ3DkcsbYNE6H8uQQuVA",
        "https://www.youtube.com/c/SomeChannel",
        "https://www.youtube.com/user/SomeUser",
    ],
)
def test_parse_youtube_channels(text):
    p = yt.parse_youtube(text)
    assert p is not None and p["kind"] == "channel"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "salom dunyo",
        "https://vimeo.com/123456",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/",
        "https://evil-youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com.evil.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/feed/subscriptions",
    ],
)
def test_parse_youtube_invalid(text):
    assert yt.parse_youtube(text) is None


# ---------------------------------------------------------------------- proxies
@pytest.mark.parametrize(
    "line,scheme,host,port,user,password",
    [
        ("1.2.3.4:8080", "http", "1.2.3.4", 8080, None, None),
        ("1.2.3.4:8080:user:pass", "http", "1.2.3.4", 8080, "user", "pass"),
        ("1.2.3.4:8080:user:pa:ss", "http", "1.2.3.4", 8080, "user", "pa:ss"),
        ("user:pass@1.2.3.4:8080", "http", "1.2.3.4", 8080, "user", "pass"),
        ("http://1.2.3.4:8080", "http", "1.2.3.4", 8080, None, None),
        ("http://user:pass@1.2.3.4:8080", "http", "1.2.3.4", 8080, "user", "pass"),
        ("socks5://user:pass@proxy.example.com:1080", "socks5", "proxy.example.com", 1080, "user", "pass"),
        ("socks5h://proxy.example.com:1080", "socks5", "proxy.example.com", 1080, None, None),
        ("https://u:p@1.2.3.4:443/", "https", "1.2.3.4", 443, "u", "p"),
    ],
)
def test_parse_proxy_line(line, scheme, host, port, user, password):
    p = parse_proxy_line(line)
    assert p is not None
    assert (p.scheme, p.host, p.port, p.username, p.password) == (scheme, host, port, user, password)


@pytest.mark.parametrize(
    "line",
    ["", "# izoh", "1.2.3.4", "1.2.3.4:abc", "1.2.3.4:99999", "ftp://1.2.3.4:21", "a:b:c:d:e", "1.2.3.4:0"],
)
def test_parse_proxy_line_invalid(line):
    try:
        p = parse_proxy_line(line)
    except ValueError:
        return
    assert p is None


def test_parse_many_dedup_and_bad():
    text = """
    # izoh
    1.2.3.4:8080
    1.2.3.4:8080
    user:pass@5.6.7.8:3128, socks5://9.9.9.9:1080; buxato
    """
    proxies, bad = parse_many(text)
    assert len(proxies) == 3
    assert bad == ["buxato"]


def test_proxy_urls_and_playwright():
    p = Proxy("http", "1.2.3.4", 8080, "u@x", "p:w")
    assert p.url == "http://u%40x:p%3Aw@1.2.3.4:8080"
    pw = p.playwright()
    assert pw == {"server": "http://1.2.3.4:8080", "username": "u@x", "password": "p:w"}
    p2 = Proxy("socks5", "1.2.3.4", 1080)
    assert p2.playwright() == {"server": "socks5://1.2.3.4:1080"}
    p3 = row_to_proxy({"id": 5, "scheme": "http", "host": "h", "port": "80", "username": None, "password": None})
    assert p3.port == 80 and p3.id == 5


async def test_proxy_pool_rotation_and_report():
    class FakeDB:
        def __init__(self):
            self.ok, self.fails = [], []

        async def proxy_ok(self, pid):
            self.ok.append(pid)

        async def proxy_fail(self, pid, dead=False):
            self.fails.append((pid, dead))

    db = FakeDB()
    rows = [
        {"id": 1, "scheme": "http", "host": "a", "port": 1},
        {"id": 2, "scheme": "http", "host": "b", "port": 2},
    ]
    pool = ProxyPool(rows, db)
    assert [pool.next().id, pool.next().id, pool.next().id] == [1, 2, 1]
    await pool.report(row_to_proxy(rows[0]), "ok")
    await pool.report(row_to_proxy(rows[0]), "bot_check")
    await pool.report(row_to_proxy(rows[1]), "timeout")
    await pool.report(row_to_proxy(rows[1]), "no_play")
    await pool.report(None, "ok")
    assert db.ok == [1]
    assert db.fails == [(1, True), (2, False)]
    assert pool.next().id == 2


# ---------------------------------------------------------------------- cookies
def test_cookies_storage_state_passthrough():
    raw = json.dumps({
        "cookies": [
            {"name": "SID", "value": "abc", "domain": ".youtube.com", "path": "/",
             "secure": True, "httpOnly": True, "sameSite": "None", "expirationDate": 1900000000},
            {"name": "bad"},
        ],
        "origins": [],
    })
    st = cookies.normalize_storage_state(raw)
    assert len(st["cookies"]) == 1
    c = st["cookies"][0]
    assert c["name"] == "SID" and c["domain"] == ".youtube.com" and c["expires"] == 1900000000.0
    assert c["sameSite"] == "None"


def test_cookies_list_format():
    raw = json.dumps([
        {"name": "LOGIN_INFO", "value": "x", "domain": ".google.com", "path": "/"},
    ])
    st = cookies.normalize_storage_state(raw)
    assert st["cookies"][0]["expires"] == -1
    assert st["cookies"][0]["secure"] is True


def test_cookies_netscape_format():
    raw = (
        "# Netscape HTTP Cookie File\n"
        ".youtube.com\tTRUE\t/\tTRUE\t1900000000\tSID\tabc\n"
        "youtube.com\tFALSE\t/\tFALSE\t0\tPREF\tf1=1\n"
        ".example.com\tTRUE\t/\tFALSE\t0\tOTHER\t1\n"
    )
    st = cookies.normalize_storage_state(raw)
    names = {c["name"]: c for c in st["cookies"]}
    assert set(names) == {"SID", "PREF", "OTHER"}
    assert names["SID"]["expires"] == 1900000000.0
    assert names["PREF"]["expires"] == -1 and names["PREF"]["secure"] is False


@pytest.mark.parametrize("raw", ["", "salom", "{}", '{"cookies": []}', '[{"name":"x","value":"1","domain":".example.com"}]', "{bad json"])
def test_cookies_invalid(raw):
    with pytest.raises(ValueError):
        cookies.normalize_storage_state(raw)


# --------------------------------------------------------------------------- db
async def test_db_proxies_lifecycle(tmp_path):
    db = Database(tmp_path / "t.db")
    await db.init()
    items = [
        {"scheme": "http", "host": "1.1.1.1", "port": 80},
        {"scheme": "http", "host": "2.2.2.2", "port": 80, "username": "u", "password": "p"},
    ]
    assert await db.add_proxies(items) == (2, 0)
    assert await db.add_proxies(items) == (0, 2)
    assert (await db.proxy_counts())["total"] == 2
    assert await db.get_pool_proxies() and len(await db.get_pool_proxies()) == 2

    rows = await db.list_proxies()
    pid1, pid2 = rows[0]["id"], rows[1]["id"]
    await db.set_proxy_test(pid1, True, 123, "5.6.7.8")
    await db.set_proxy_test(pid2, False)
    counts = await db.proxy_counts()
    assert counts["ok"] == 1 and counts["dead"] == 1 and counts["total"] == 2
    row1 = (await db.list_proxies("ok"))[0]
    assert row1["latency_ms"] == 123 and row1["ip"] == "5.6.7.8" and row1["last_checked"]

    pool = await db.get_pool_proxies()
    assert [r["id"] for r in pool] == [pid1]
    await db.proxy_fail(pid1, dead=False)
    await db.proxy_fail(pid1, dead=False)
    assert (await db.proxy_counts())["ok"] == 1  # 3 martagacha yashaydi
    await db.proxy_fail(pid1, dead=False)
    assert (await db.proxy_counts())["dead"] == 2

    assert await db.reset_dead_proxies() == 2
    assert (await db.proxy_counts())["unknown"] == 2
    await db.set_proxy_test(pid1, False)
    assert await db.delete_dead_proxies() == 1
    assert (await db.proxy_counts())["total"] == 1
    await db.delete_all_proxies()
    assert (await db.proxy_counts())["total"] == 0
    await db.close()


async def test_db_jobs_lifecycle(tmp_path):
    db = Database(tmp_path / "t.db")
    await db.init()
    jid = await db.create_job("views", 100, 100, "https://youtu.be/x", "Title <b>", "vid123", {"count": 5})
    job = await db.get_job(jid)
    assert job["status"] == "queued" and json.loads(job["params"]) == {"count": 5}
    await db.update_job(jid, status="running", started=time.time(), bogus_field="x")
    job = await db.get_job(jid)
    assert job["status"] == "running"
    assert not hasattr(job, "bogus_field") and "bogus_field" not in job
    active = await db.active_jobs()
    assert len(active) == 1
    assert await db.mark_interrupted_jobs() == 1
    job = await db.get_job(jid)
    assert job["status"] == "error" and job["error"]
    jobs = await db.list_jobs()
    assert len(jobs) == 1 and jobs[0]["id"] == jid
    await db.close()


async def test_db_accounts_and_subs(tmp_path):
    db = Database(tmp_path / "t.db")
    await db.init()
    a1 = await db.add_account("acc1", "/tmp/a1.json")
    a2 = await db.add_account("acc2", "/tmp/a2.json")
    assert (await db.count_accounts()) == {"total": 2, "active": 2, "invalid": 0}
    await db.mark_account_used(a1, "invalid")
    assert (await db.count_accounts())["invalid"] == 1
    assert [a["id"] for a in await db.list_accounts(active_only=True)] == [a2]

    await db.add_subs_log(a1, "chan1")
    await db.add_subs_log(a1, "chan1")
    assert await db.subs_seen("chan1") == {a1}
    assert await db.subs_seen("chan2") == set()

    removed = await db.delete_account(a1)
    assert removed == "/tmp/a1.json"
    assert await db.delete_account(a1) is None
    assert await db.subs_seen("chan1") == set()
    files = await db.delete_all_accounts()
    assert files == ["/tmp/a2.json"]
    assert (await db.count_accounts())["total"] == 0

    assert await db.get_setting("x", "def") == "def"
    await db.set_setting("x", "1")
    await db.set_setting("x", "2")
    assert await db.get_setting("x") == "2"
    await db.close()


# ------------------------------------------------------------------------ texts
def test_texts_helpers():
    assert texts.e("<b>&") == "&lt;b&gt;&amp;"
    assert texts.fmt_dur(0) == "00:00"
    assert texts.fmt_dur(75) == "01:15"
    assert texts.fmt_dur(3725) == "1:02:05"
    assert texts.progress_bar(5, 10, 10) == "▓▓▓▓▓░░░░░"
    assert texts.progress_bar(0, 0) == ""
    assert texts.progress_bar(20, 10, 4) == "▓▓▓▓"


def test_job_texts_escape_and_progress():
    job = {
        "id": 7, "type": "views", "url": "https://youtu.be/abc?a=1&b=<2>",
        "title": "A <script> & B", "params": {"count": 10, "watch_seconds": 45, "workers": 2},
        "started": time.time() - 65,
    }

    class P:
        ok, failed, workers, proxies = 3, 1, 2, 0
        started = job["started"]

    jq = texts.job_queued_text(job)
    assert "A &lt;script&gt; &amp; B" in jq and "<script>" not in jq
    jp = texts.job_progress_text(job, P())
    assert "4/10" in jp and "40%" in jp and "Proksisiz" in jp and "01:05" in jp
    jf = texts.job_final_text(
        {**job, "finished": job["started"] + 120},
        {"ok": 3, "failed": 1, "reasons": {"ok": 3, "bot_check": 1}},
        "done",
    )
    assert "A &lt;script&gt; &amp; B" in jf and "bot tekshiruvi" in jf and "02:00" in jf


def test_menu_and_settings_when_no_proxies():
    acc = {"total": 0, "active": 0, "invalid": 0}
    t = texts.menu_text({"total": 0, "ok": 0, "unknown": 0, "dead": 0}, acc, 45, 2, False)
    assert "Proksi qo'shilmagan" in t
    assert "Proksisiz" in texts.no_proxy_warning({"ok": 0, "unknown": 0})
    assert texts.no_proxy_warning({"ok": 1, "unknown": 0}) == ""


def test_jobs_list_text():
    t = texts.jobs_list_text([
        {"id": 1, "type": "views", "status": "done", "ok": 5, "failed": 0, "params": json.dumps({"count": 5}),
         "title": "Video <1>", "finished": time.time() - 120},
        {"id": 2, "type": "subs", "status": "running", "ok": 0, "failed": 0, "params": "{}", "title": "", "created": time.time()},
    ])
    assert "#1" in t and "5/5" in t and "Video &lt;1&gt;" in t and "2 daq oldin" in t
    assert "Hozircha vazifalar yo'q" in texts.jobs_list_text([])


# -------------------------------------------------------------------- keyboards
def _kb_data(markup):
    return [[b.callback_data for b in row] for row in markup.inline_keyboard]


def test_keyboards():
    assert _kb_data(keyboards.main_menu(False))[2] == ["m:proxies", "m:jobs"]
    assert len(keyboards.main_menu(False).inline_keyboard) == 4
    assert _kb_data(keyboards.main_menu(False))[3] == ["m:settings", "m:help"]
    assert _kb_data(keyboards.main_menu(True))[3] == ["m:smm", "m:settings", "m:help"]
    assert _kb_data(keyboards.options("v:c:", [10, 25], "custom", "m:views")) == [
        ["v:c:10", "v:c:25"], ["v:c:custom"], ["m:views"],
    ]
    assert _kb_data(keyboards.settings_kb(2, 45, 2, (30, 45, 60))) == [
        ["st:w:1", "st:w:2"], ["st:s:30", "st:s:45", "st:s:60"], ["m:menu"],
    ]
    accounts = [{"id": 3, "label": "akkaunt <x>"}, {"id": 4, "label": ""}]
    data = _kb_data(keyboards.accounts_kb(accounts))
    assert data[0] == ["sa:add"] and data[1] == ["sa:del:3"] and data[3] == ["sa:clear"]
    assert _kb_data(keyboards.jobs_kb([
        {"id": 1, "status": "done"}, {"id": 2, "status": "running"},
    ]))[0] == ["j:cancel:2"]


# --------------------------------------------------------------------------- smm
class _FakeResponse:
    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data


async def test_smm_client_units(monkeypatch):
    def make_client(data):
        calls = []

        async def fake_call(self, **payload):
            calls.append(payload)
            if isinstance(data, Exception):
                raise data
            return data

        c = SMMClient("https://panel.example/api/v2", "key123")
        monkeypatch.setattr(SMMClient, "_call", fake_call)
        return c, calls

    c, calls = make_client({"balance": "12.5", "currency": "USD"})
    assert await c.balance() == {"balance": "12.5", "currency": "USD"}
    assert calls[0]["action"] == "balance"

    c, calls = make_client([{"service": 1, "name": "YT subs"}])
    assert len(await c.services()) == 1 and len(await c.services()) == 1
    assert len(calls) == 1  # kesh ishladi

    c, calls = make_client({"order": 555})
    assert await c.add_order(10, "https://youtu.be/x", 100) == 555
    assert calls[0] == {"action": "add", "service": "10", "link": "https://youtu.be/x", "quantity": 100}

    monkeypatch.undo()  # _call ni asl holatiga qaytaramiz
    import boosttube.smm as smm_mod

    for payload, expect in (
        ({"error": "Not enough funds"}, "Not enough funds"),
        ({"order": 42}, None),
    ):
        class FakeAsyncClient:
            def __init__(self, *a, **kw):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def post(self, *a, **kw):
                return _FakeResponse(payload)

        monkeypatch.setattr(smm_mod.httpx, "AsyncClient", FakeAsyncClient)
        c = SMMClient("https://panel.example/api/v2", "key123")
        if expect:
            with pytest.raises(SMMError, match=expect):
                await c.add_order(1, "x", 1)
        else:
            assert await c.add_order(1, "x", 1) == 42
