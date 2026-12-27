import csv
import datetime as dt
import json
import sqlite3
import time

import pytest

from kilowatcher import accounts, config, db, tokens
from kilowatcher.accounts import DAY, H5, WEEK, Limits

A, B = "11111111-aaaa-4aaa-8aaa-111111111111", "22222222-bbbb-4bbb-8bbb-222222222222"
HA, HB = accounts.account_id(A), accounts.account_id(B)
NOW = 1_798_000_000 // 600 * 600


def iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat().replace("+00:00", "Z")


def msg(i, t, out=100, read=1000, content=()):
    return {"type": "assistant", "requestId": f"r{i}", "uuid": f"u{i}", "timestamp": iso(t),
            "message": {"id": f"m{i}", "model": "claude-opus-5-6", "content": list(content),
                        "usage": {"input_tokens": 10, "output_tokens": out,
                                  "cache_read_input_tokens": read}}}


def owner(a):
    return {"type": "bridge-session", "ownerAccountUuid": a, "ownerOrganizationUuid": "org-" + a}


def limit(i, t, resets, kind="five_hour"):
    return {"type": "assistant", "uuid": f"L{i}", "timestamp": iso(t), "isApiErrorMessage": True,
            "quotaLimits": {"resetsAt": resets, "rateLimitType": kind},
            "message": {"model": "<synthetic>", "usage": {}, "content": [
                {"type": "text", "text": "You've hit your 5-hour limit"}]}}


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """An empty Kilowatcher with its own database, Claude folder and app folders."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "data" / "k.db")
    monkeypatch.setattr(config, "SETTINGS_PATH", tmp_path / "data" / "settings.json")
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(db, "_conn", None)
    monkeypatch.setattr(accounts, "signed_in", lambda: HA)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    for c in (accounts._cache, accounts._share_cache, accounts._seen_remote):
        c.clear()
    root = tmp_path / "projects"
    root.mkdir()
    config.save({"claude_projects_dir": str(root)})

    def write(name, *lines, mode="w"):
        f = root / "G--Game" / name
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, mode, encoding="utf-8") as fh:
            fh.writelines(json.dumps(x) + "\n" for x in lines)
    yield write
    if db._conn:
        db._conn.close()


def rows(sql):
    return db.execute(sql)


def test_account_time_and_chat_per_message(pc):
    t = NOW - 7200
    pc("c1.jsonl", msg(1, t), {"type": "custom-title", "customTitle": "Boss fight"}, owner(A),
       msg(2, t + 60), msg(2, t + 61, out=150), owner(B), msg(3, t + 120))
    pc("c1/subagents/agent-x.jsonl", msg(4, t + 130), msg(5, t + 30))
    tokens.scan()
    got = {k: (a, s, c, h) for k, a, s, c, h in rows(
        "SELECT msg_key, account, acct_src, chat, helper FROM token_msgs")}
    assert got["m1|r1"] == (HA, "near", "c1", 0)
    assert got["m2|r2"] == (HA, "record", "c1", 0)
    assert got["m3|r3"] == (HB, "record", "c1", 0)
    assert got["m4|r4"] == (HB, "record", "c1", 1) and got["m5|r5"] == (HA, "record", "c1", 1)
    assert rows("SELECT ts, output FROM token_msgs WHERE msg_key='m2|r2'") == [(t + 60, 150)]
    assert rows("SELECT title FROM ai_chats") == [("Boss fight",)]
    # continues with the same account after an incremental read
    pc("c1.jsonl", msg(6, t + 200), mode="a")
    tokens.scan()
    assert rows("SELECT account FROM token_msgs WHERE msg_key='m6|r6'") == [(HB,)]
    # only hashes are stored
    dump = "\n".join(db._conn.iterdump())
    assert A not in dump and B not in dump


def test_copied_chat_counts_once_and_stays_with_the_original(pc):
    t = NOW - 7200
    pc("old.jsonl", owner(A), msg(1, t))
    time.sleep(0.05)
    pc("copy.jsonl", msg(1, t), owner(B), msg(2, t + 60))
    tokens.scan()
    assert rows("SELECT msg_key, chat, account FROM token_msgs ORDER BY ts") == [
        ("m1|r1", "old", HA), ("m2|r2", "copy", HB)]


def test_unknown_chat_can_be_assigned(pc):
    pc("a.jsonl", owner(A), msg(1, NOW - 100))
    pc("b.jsonl", msg(2, NOW - 50))
    tokens.scan()
    assert accounts.overview(7, NOW)["unknown_chats"] == 1
    accounts.assign("b", HA)
    assert rows("SELECT account, acct_src FROM token_msgs WHERE chat='b'") == [(HA, "user")]
    with pytest.raises(ValueError):
        accounts.assign("b", "nonsense")
    accounts.assign("b", None)
    assert rows("SELECT account FROM token_msgs WHERE chat='b'") == [(None,)]


def test_desktop_app_records(pc, tmp_path):
    base = tmp_path / "local" / "Claude-Data" / "app"
    d = base / "claude-code-sessions" / A / "org-1"
    d.mkdir(parents=True)
    (d / "local_1.json").write_text(json.dumps({"cliSessionId": "c1", "title": "x"}))
    (base / "plan-usage-history.json").write_text(json.dumps({"version": 2, "samples": [
        {"t": (NOW - 60) * 1000, "org": "org-1", "u": {"fh": 40, "sd": 70}},
        {"t": (NOW - 50) * 1000, "org": "someone-else", "u": {"fh": 1, "sd": 2}},
        {"t": (NOW - 40) * 1000, "org": "org-1", "u": {}}, "junk"]}))
    pc("c1.jsonl", msg(1, NOW - 300))
    tokens.scan()
    assert rows("SELECT account, acct_src FROM token_msgs") == [(HA, "app")]
    assert rows("SELECT * FROM ai_usage") == [(HA, NOW - 60, 40, 70)]
    a = accounts.overview(7, NOW)["accounts"][0]
    assert (a["h5_pct"], a["h5_src"], a["week_pct"], a["signed_in"]) == (40, "shown", 70, True)


def test_limit_text():
    noon = dt.datetime(2026, 12, 26, 12, 0).timestamp()
    f = lambda s: accounts.limit_from_text(s, noon)  # noqa: E731
    at = lambda *a: dt.datetime(*a).timestamp()  # noqa: E731
    assert f("You've hit your 5-hour limit · resets 4:20pm (Asia/Kolkata)") == ("5h", at(2026, 12, 26, 16, 20))
    assert f("You've hit your 5-hour limit · resets 4am") == ("5h", at(2026, 12, 27, 4, 0))
    assert f("You've hit your weekly limit · resets Jan 2, 5:30am") == ("week", at(2027, 1, 2, 5, 30))
    assert f("spend limit · your 5-hour limit resets 12:10am")[1] == at(2026, 12, 27, 0, 10)
    assert f("API Error: Connection lost") is None


def test_windows_hit_waste_and_full_week():
    r = NOW - 20 * 3600
    uses = [(r - H5 + 60, 5), (r - 600, 5),            # hit the limit
            (r + 3600, 4)]                              # next window, 40% used
    lim = Limits(uses, [(NOW - WEEK, 0, 0)], [(r - 500, "5h", r)], NOW)
    w = lim.report(NOW - 7 * DAY)["windows"]
    assert [(x["exact"], x["used_pct"], x["left_pct"]) for x in w] == [(True, 100, 0), (False, 40, 60)]
    assert w[0]["end"] == r and w[1]["src"] == "est"
    # room left in the week: the unused 60% is lost; with the week used up it isn't
    room = Limits(uses, [(NOW - WEEK + DAY, 0, 10), (r + 2 * H5, 0, 50)], [(r - 500, "5h", r)], NOW)
    assert room.report(NOW - 7 * DAY)["windows"][1]["wasted"] is True
    full = Limits(uses, [(r, 0, 100), (r + 2 * H5, 0, 100)], [(r - 500, "5h", r)], NOW)
    assert full.report(NOW - 7 * DAY)["windows"][1]["wasted"] is False


def test_week_reset_exact_ranged_early_and_due():
    r = NOW - 3 * DAY
    exact = Limits([], [], [(r - DAY, "week", r)], NOW)
    assert exact.next_week_reset() == (r + WEEK, r + WEEK)
    seen = Limits([], [(r - DAY, 0, 60), (r, 0, 2), (NOW - 60, 0, 30)], [], NOW)
    assert seen.next_week_reset() == (r - DAY + WEEK, r + WEEK)
    assert seen.report(NOW - WEEK)["weeks"][0]["left_pct"] == 40
    # announced for r+DAY, but the percentage was already back down before that
    early = Limits([], [(r - DAY, 0, 100), (r, 0, 2)], [(r - DAY, "week", r + DAY)], NOW)
    assert early.week_resets() == [(r - DAY, r)]
    # seven days are over and Claude still shows the old week
    s = NOW - WEEK - 3600
    due = Limits([], [(s - DAY, 0, 90), (s, 0, 0), (NOW - DAY, 0, 86), (NOW - 60, 0, 92)], [], NOW)
    assert due.next_week_reset() == (NOW, NOW) and due.week_percent(NOW) == (92.0, "shown")


def test_blocked_unless_claude_showed_less_since():
    hit = [(NOW - 600, "5h", NOW + 3600)]
    assert Limits([], [], hit, NOW).blocked_until() == ("5h", NOW + 3600)
    assert Limits([], [(NOW - 60, 3, 10)], hit, NOW).blocked_until() is None


def test_advice_puts_the_soonest_reset_first():
    base = {"blocked": None, "h5_pct": 0, "week_src": "est", "last_used": NOW - 9 * 3600}
    a = {**base, "id": "a", "label": "Account A", "week_pct": 60,
         "week_resets": NOW + 13 * 3600, "week_resets_from": NOW + 13 * 3600}
    b = {**base, "id": "b", "label": "Account B", "week_pct": 5,
         "week_resets": NOW + 4 * DAY, "week_resets_from": NOW + 4 * DAY}
    c = {**base, "id": "c", "label": "Account C", "week_pct": 99, "week_resets": NOW + 60,
         "week_resets_from": NOW + 60}
    out = accounts.advice([b, c, a], NOW)
    assert [x["label"] for x in out] == ["Account A", "Account B"]
    assert out[0]["first"] and out[0]["text"] == \
        "unused for 9 hours, week resets in 13 hours, about 40% left"
    a["blocked"] = {"kind": "5h", "until": NOW + 3600}
    assert accounts.advice([a, b], NOW)[0]["label"] == "Account B"


def test_chat_split_memory_tools_and_waiting(pc):
    t = NOW - 3 * 3600
    call = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "secret cmd"}}
    res = {"type": "user", "timestamp": iso(t + 5), "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": [
            {"type": "text", "text": "x" * 400}, {"type": "image", "source": {}}]}]}}
    pc("c1.jsonl", {"type": "custom-title", "customTitle": "Big one"}, owner(A),
       msg(1, t, content=[call]), res, msg(2, t + 60, read=250_000), limit(1, t + 90, t + 3600))
    pc("c1/subagents/agent-1.jsonl", msg(3, t + 70, read=5))
    tokens.scan()
    o = accounts.overview(7, NOW)
    c = o["chats"][0]
    assert (c["written"], c["new"], c["reread"]) == (300, 30, 251_005)
    assert c["memory"] == 250_010 and c["big"]
    assert {x["kind"]: (x["calls"], x["tokens"]) for x in o["tools"]} == {
        "commands": (1, 100), "pictures": (1, accounts.PICTURE_TOKENS)}
    text = " ".join(w["text"] for w in o["warnings"])
    assert "Big one” (250k)" in text and "“Big one” can go on" in text
    assert "secret" not in "\n".join(db._conn.iterdump())


def test_sharing_is_off_until_asked_and_merges_by_account(pc):
    t = time.time() - 1200
    pc("c1.jsonl", {"type": "custom-title", "customTitle": "Private title"}, owner(A), msg(1, t))
    tokens.scan()
    assert accounts.share_payload() is None
    config.save({"ai_sync": True})
    p = json.loads(json.dumps(accounts.share_payload()))
    assert "Private title" not in json.dumps(p) and "G--Game" not in json.dumps(p)
    accounts.store_remote("f" * 32, "Laptop", p)
    accounts.store_remote("f" * 32, "Laptop", {**p, "made": p["made"] + 1})  # no double count
    a = accounts.overview(7)["accounts"][0]
    assert a["today"]["msgs"] == 2 or a["week"]["msgs"] == 2
    assert set(a["by_pc"]) == {"This PC", "Laptop"}
    accounts.store_remote("e" * 32, "Bad", {"made": 1, "buckets": [["<script>", 1, 1, 1, 1, 1, 1]],
                                            "usage": "x", "limits": [], "names": {}})
    assert rows("SELECT COUNT(*) FROM remote_tokens WHERE account LIKE '<%'") == [(0,)]
    accounts.store_remote("f" * 32, "Laptop", None)  # switched off over there
    assert rows("SELECT COUNT(*) FROM remote_tokens") == [(0,)]


def test_export(pc, tmp_path):
    t = time.time() - 60
    pc("c1.jsonl", {"type": "custom-title", "customTitle": "=1+1"}, owner(A), msg(1, t))
    tokens.scan()
    day = dt.date.fromtimestamp(t).isoformat()
    f = accounts.export_csv(day, day, tmp_path)
    got = list(csv.reader(open(f, encoding="utf-8-sig")))
    assert got[1][1:4] == ["Account A", "'=1+1", "G--Game"] and got[1][6:9] == ["100", "10", "1000"]
    assert accounts.export_csv(day, day, tmp_path) != f
    with pytest.raises(ValueError):
        accounts.export_csv("2026-12-02", "2026-12-01", tmp_path)


def test_upgrade_keeps_old_messages_and_reads_again(pc, tmp_path):
    old = tmp_path / "old.db"
    c = sqlite3.connect(old)
    c.executescript("CREATE TABLE token_files(path TEXT PRIMARY KEY, size INTEGER, offset INTEGER);"
                    "CREATE TABLE token_msgs(msg_key TEXT PRIMARY KEY, day TEXT, project TEXT, model "
                    "TEXT, input INTEGER, output INTEGER, cache_write INTEGER, cache_write_1h INTEGER,"
                    "cache_read INTEGER);"
                    "INSERT INTO token_files VALUES('x',1,1);"
                    "INSERT INTO token_msgs VALUES('gone|1','2026-11-01','p','m',1,2,3,4,5);"
                    "INSERT INTO token_msgs VALUES('m1|r1','2026-12-01','p','m',10,100,0,0,1000);")
    c.executescript(db.SCHEMA)
    db._migrate(c)
    db._migrate(c)
    assert c.execute("SELECT COUNT(*) FROM token_files").fetchone() == (0,)
    c.execute(tokens.MSG_SQL, ("m1|r1", "2026-12-01", "p", "m", 10, 100, 0, 0, 1000, 5.0, "c", 0))
    assert c.execute("SELECT ts, chat FROM token_msgs ORDER BY msg_key").fetchall() == [
        (None, None), (5.0, "c")]
    c.close()
