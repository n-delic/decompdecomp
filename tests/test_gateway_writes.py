"""add_note and upvote_repair_example written by the MCP gateway itself (gateway/src/writes.rs): the same rows and the
same reply as the app's handlers, reported to the app, and left to the app whenever the gateway can't be exact."""
import threading
import time
from types import SimpleNamespace

import pytest

from decompnet.app import gateway_writes, mcp_gateway, tool_reader
from tests.test_gateway_native import call, setup  # noqa: F401  (the fixture)

pytestmark = pytest.mark.skipif(mcp_gateway.built() is None,
                                reason="the gateway isn't built (cargo build --release in gateway/)")

SESSIONS = """CREATE TABLE IF NOT EXISTS helper_sessions(
      id INTEGER PRIMARY KEY, helper_id INTEGER NOT NULL, project TEXT NOT NULL, kind TEXT NOT NULL,
      model TEXT NOT NULL, agent TEXT NOT NULL, started_at REAL NOT NULL, ended_at REAL,
      outcome TEXT NOT NULL DEFAULT '', task TEXT NOT NULL DEFAULT '')"""
TABLES = ("notes", "events", "repair_example_votes", "settings")


def text_of(reply):
    return reply["result"]["content"][0]["text"]


def snapshot(net):
    return {"notes": [dict(r) for r in net.store.all("SELECT * FROM notes ORDER BY id")],
            "events": [dict(r) for r in net.store.all("SELECT * FROM events ORDER BY id")],
            "repair_example_votes": [dict(r) for r in net.store.all("SELECT * FROM repair_example_votes ORDER BY example_id,agent_id")],
            "settings": [dict(r) for r in net.store.all("SELECT * FROM settings WHERE key LIKE 'candidate-quality:%' OR key LIKE 'release-receipts:%' ORDER BY key")]}


def restore(net, saved):
    with net.store.tx() as db:
        for table in TABLES:
            db.execute("DELETE FROM settings WHERE key LIKE 'candidate-quality:%' OR key LIKE 'release-receipts:%'" if table == "settings" else f"DELETE FROM {table}")
            for row in saved[table]:
                db.execute(f"INSERT INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))})", list(row.values()))


def comparable(saved):
    """What a call wrote, without the ids and the clock."""
    return {table: [{k: v for k, v in row.items() if k not in ("id", "created_at")} for row in rows]
            for table, rows in saved.items()}


def fresh(rows, earlier):
    now = time.time()
    return all(abs(row["created_at"] - now) < 30 for row in rows if row not in earlier and "created_at" in row)


def both(s, name, arguments):
    """The app's reply and rows for a call, then the gateway's for the same call from the same state."""
    start = snapshot(s.net)
    from_app = call(s.app, s.token, name, arguments)
    by_app = snapshot(s.net)
    restore(s.net, start)
    s.reached.clear()
    from_gateway = call(s.gateway.url, s.token, name, arguments)
    by_gateway = snapshot(s.net)
    assert s.reached == [], "the app ran it"
    assert from_gateway == from_app
    assert comparable(by_gateway) == comparable(by_app)
    assert fresh(by_gateway["notes"], start["notes"]) and fresh(by_gateway["events"], start["events"])
    return from_gateway, by_gateway, start


def route(s, **changes):
    routes = tool_reader.routes(s.net, SimpleNamespace(assignments={s.agent.id: "game"}), SimpleNamespace(data={}))
    for key, value in changes.items():
        if key == "fork":
            routes["projects"]["game"]["fork"] = value
        else:
            routes[key] = value
    s.state["routes"] = lambda: {**routes, "at": time.time()}  # (fresh, as the app's are every second)
    s.gateway.changed()
    time.sleep(0.3)


@pytest.fixture
def writing(setup):  # noqa: F811
    s = setup
    s.net.store.conn.execute(SESSIONS)
    s.net.store.conn.commit()
    route(s)
    return s


def wait_report(s, count):
    deadline = time.time() + 5
    while len(s.reports) < count and time.time() < deadline:
        time.sleep(0.02)


NOTES = [
    "Tried a different loop shape; the second block still differs.",
    "  padded with spaces and a tab\t ",
    "\u001fUnicode — café ✓ and a \u00a0 no-break space\u001c",
    "x" * 5000,
    "multi\nline\r\nnote with 'quotes' and \"double\" and \\backslashes\\",
]


@pytest.mark.parametrize("text", NOTES)
def test_a_note_is_written_exactly_as_the_app_writes_it(writing, text):
    reply, saved, _ = both(writing, "add_note", {"text": text, "function": "f"})
    assert text_of(reply) == "Noted. Other agents will see it when they open f."
    assert len(saved["notes"]) == 1 and len(saved["events"]) >= 1
    assert saved["events"][-1]["kind"] == "note" and saved["events"][-1]["detail"] == "f"
    assert saved["notes"][0]["text"] == text.strip()[:4000]
    assert saved["notes"][0]["score_before"] == saved["notes"][0]["score_after"] == 10  # (the saved score, as the app records it)


def test_the_app_is_told_of_each_write(writing):
    s = writing
    both(s, "add_note", {"text": "first finding", "function": "f"})
    wait_report(s, 1)
    report = s.reports[-1]["call"]
    assert (report["name"], report["slug"], report["agent_id"]) == ("add_note", "game", s.agent.id)
    assert report["arguments"] == {"text": "first finding", "function": "f"}
    assert report["write"] == {"kind": "note", "function": "f", "function_id": s.net._function("f", "game")["id"]}
    assert report["content"] == "Noted. Other agents will see it when they open f."


def test_the_same_finding_twice_is_kept_once_as_in_the_app(writing):
    s = writing
    call(s.gateway.url, s.token, "add_note", {"text": "same finding", "function": "f"})
    first = snapshot(s.net)
    reply = call(s.gateway.url, s.token, "add_note", {"text": "same finding", "function": "f"})
    assert snapshot(s.net) == first
    assert reply == call(s.app, s.token, "add_note", {"text": "same finding", "function": "f"})
    assert snapshot(s.net) == first


def test_a_note_on_a_matched_function_is_kept_every_time(writing):
    s = writing
    with s.net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched', matched_source='int f(){return 1;}' WHERE name='f'")
    call(s.gateway.url, s.token, "add_note", {"text": "after the match", "function": "f"})
    call(s.gateway.url, s.token, "add_note", {"text": "after the match", "function": "f"})
    assert [n["text"] for n in snapshot(s.net)["notes"]] == ["after the match", "after the match"]
    assert s.reached == []


def test_a_session_note_is_appended_to_as_in_the_app(writing):
    s = writing
    fn = s.net._function("f", "game")
    now = time.time()
    with s.net.store.tx() as db:
        db.execute("INSERT INTO helper_sessions(id,helper_id,project,kind,model,agent,started_at) VALUES(5,1,'game','claude','m',?,?)",
                   (s.agent.name, now - 600))
        # tries of this helper in the session: 9 then 4, built on the same inputs
        for score, at, before in ((9, now - 300, 10), (4, now - 200, 9)):
            db.execute("INSERT INTO attempts(function_id,agent_id,source,score,compiled,created_at,score_before,handoff_inputs) "
                       "VALUES(?,?,?,?,1,?,?,?)", (fn["id"], s.agent.id, f"int f(){{return {score};}}", score, at, before, "a" * 64))
    _, saved, _ = both(s, "add_note", {"text": "first handoff", "function": "f"})
    assert saved["notes"][0]["session_id"] == 5 and saved["notes"][0]["handoff_inputs"] == "a" * 64
    assert saved["notes"][0]["score_after"] == 4
    # (the second note of the session joins the first, from either side)
    call(s.gateway.url, s.token, "add_note", {"text": "first handoff", "function": "f"})
    reply, saved, start = both(s, "add_note", {"text": "second handoff", "function": "f"})
    assert len(saved["notes"]) == 1 and saved["notes"][0]["text"] == "first handoff\n\nsecond handoff"
    # a note already inside it adds nothing to its text
    both(s, "add_note", {"text": "first handoff", "function": "f"})


def test_a_helper_without_a_session_gets_the_scores_between_its_notes(writing):
    s = writing
    fn = s.net._function("f", "game")
    now = time.time()
    with s.net.store.tx() as db:
        db.execute("INSERT INTO attempts(function_id,agent_id,source,score,compiled,created_at,score_before) VALUES(?,?,?,?,1,?,?)",
                   (fn["id"], s.agent.id, "int f(){return 3;}", 3, now - 5, 10))
    both(s, "add_note", {"text": "after a try", "function": "f"})


def test_votes_are_written_as_the_app_writes_them(writing):
    s = writing
    pid = s.net._function("f", "game")["project_id"]
    fid = s.net._function("f", "game")["id"]
    with s.net.store.tx() as db:
        db.execute("INSERT INTO repair_examples(id,project_id,function_id,created_at,evidence,category) VALUES(7,?,?,?,'{}','types')",
                   (pid, fid, time.time()))
        db.execute("INSERT INTO repair_examples(id,project_id,function_id,created_at,evidence,category,status) VALUES(8,?,?,?,'{}','types','dismissed')",
                   (pid, fid, time.time()))
    reply, saved, _ = both(writing, "upvote_repair_example", {"id": 7})
    assert text_of(reply) == "Upvoted repair example #7." and saved["repair_example_votes"] == [{"example_id": 7, "agent_id": s.agent.id}]
    wait_report(s, 1)
    assert s.reports[-1]["call"]["write"] == {"kind": "vote", "example": 7, "added": True}
    s.reached.clear()
    again = call(s.gateway.url, s.token, "upvote_repair_example", {"id": 7})
    assert text_of(again) == "You already upvoted repair example #7." and s.reached == []
    assert again == call(s.app, s.token, "upvote_repair_example", {"id": 7})
    assert snapshot(s.net)["repair_example_votes"] == saved["repair_example_votes"]
    # no such example, a dismissed one, an ID the app refuses: the app answers, with its own words
    for arguments in ({"id": 99}, {"id": 8}, {"id": 0}, {"id": -3}, {"id": 7.0}, {"id": "7"}, {"id": 7, "x": 1}):
        s.reached.clear()
        from_gateway = call(s.gateway.url, s.token, "upvote_repair_example", arguments)
        assert s.reached == ["upvote_repair_example"], arguments
        assert from_gateway == call(s.app, s.token, "upvote_repair_example", arguments)
    assert snapshot(s.net)["repair_example_votes"] == saved["repair_example_votes"]


DECLINED = [
    ("empty", {"text": "   \n", "function": "f"}),
    ("blank_function", {"text": "x", "function": ""}),
    ("no_function", {"text": "x"}),
    ("unknown_function", {"text": "x", "function": "nowhere"}),
    ("address", {"text": "x", "function": "0x80001000"}),
    ("spaced_function", {"text": "x", "function": " f "}),
    ("deep_permuter", {"text": "Deep permuter: 3 tries, best 4", "function": "f"}),
    ("bookkeeping", {"text": "Released because its agent stopped (x); its attempts are kept.", "function": "f"}),
    ("tries", {"text": "User's max tries reached (3/3); best attempt retained.", "function": "f"}),
    ("permutation", {"text": "Deep permutation turn ended; improvements shared.", "function": "f"}),
    ("extra_argument", {"text": "x", "function": "f", "project": "game"}),
    ("not_text", {"text": 5, "function": "f"}),
]


@pytest.mark.parametrize("label,arguments", DECLINED)
def test_what_the_gateway_cannot_reproduce_is_left_to_the_app(writing, label, arguments):
    s = writing
    start = snapshot(s.net)
    from_app = call(s.app, s.token, "add_note", arguments)
    by_app = snapshot(s.net)
    restore(s.net, start)
    s.reached.clear()
    from_gateway = call(s.gateway.url, s.token, "add_note", arguments)
    # (the app ran it, once; a call its schema refuses never reaches the handler, and the refusal is the app's)
    assert s.reached == ([] if label in ("no_function", "not_text") else ["add_note"]), label
    assert "Noted" not in text_of(from_gateway) or label not in ("no_function", "not_text")
    assert from_gateway == from_app
    assert comparable(snapshot(s.net)) == comparable(by_app)


@pytest.mark.parametrize("case", ["not_writer", "app_only", "busy", "fork", "stale", "hidden"])
def test_the_app_answers_when_it_has_not_said_the_gateway_may(writing, case):
    s = writing
    arguments = {"text": "careful", "function": "f"}
    start = snapshot(s.net)
    from_app = call(s.app, s.token, "add_note", arguments)
    by_app = snapshot(s.net)
    restore(s.net, start)
    if case == "not_writer":
        route(s, writers=[])
    elif case == "app_only":
        route(s, app_only=[s.agent.id])
    elif case == "busy":
        route(s, busy=["game"])
    elif case == "fork":
        route(s, fork=True)
    elif case == "hidden":
        route(s, hidden={str(s.agent.id): ["add_note"]})
    elif case == "stale":
        s.state["routes"] = lambda: (_ for _ in ()).throw(RuntimeError("the app stalled"))
        time.sleep(5.5)
    s.reached.clear()
    from_gateway = call(s.gateway.url, s.token, "add_note", arguments)
    assert s.reached == ["add_note"]
    assert from_gateway == from_app
    assert comparable(snapshot(s.net)) == comparable(by_app)


def test_a_write_waits_for_nobody_and_never_happens_twice(writing):
    """Another writer holds the project's lock: the gateway gives up with nothing written, and the app's own run of
    the call, which waits for that lock, is the only write."""
    s = writing
    held, done = threading.Event(), threading.Event()
    store = s.net.project_store("game")

    def hold():
        with store.tx():
            held.set()
            done.wait(20)
    holder = threading.Thread(target=hold)
    holder.start()
    assert held.wait(5)
    threading.Timer(5, done.set).start()
    started = time.time()
    reply = call(s.gateway.url, s.token, "add_note", {"text": "wait for it", "function": "f"})
    holder.join()
    assert time.time() - started >= 3  # (the gateway tried for its three seconds before the app took over)
    assert text_of(reply) == "Noted. Other agents will see it when they open f."
    assert [n["text"] for n in snapshot(s.net)["notes"]] == ["wait for it"]
    assert s.reached == ["add_note"]


def test_the_helpers_the_app_lets_the_gateway_write_for(writing):
    s = writing
    helpers = {s.agent.id: "game"}
    assert gateway_writes.writers(s.net, helpers) == [s.agent.id]
    assert tool_reader.routes(s.net, SimpleNamespace(assignments=helpers), SimpleNamespace(data={}))["writers"] == [s.agent.id]
    s.net.__dict__["_agent_focus"] = {s.agent.id: {"slug": "game"}}
    assert gateway_writes.writers(s.net, helpers) == []
    del s.net.__dict__["_agent_focus"]
    s.net.__dict__["_automatic_assignment"] = {s.agent.id: SimpleNamespace(slug="game")}
    assert gateway_writes.writers(s.net, helpers) == []
    del s.net.__dict__["_automatic_assignment"]
    for scope in ("_asset_investigators", "_boundary_investigators", "_data_agents", "_port_agents"):
        s.net.__dict__[scope] = {s.agent.id: object()}
        assert gateway_writes.writers(s.net, helpers) == [], scope
        del s.net.__dict__[scope]
    from decompnet.app import session_budget
    budget = session_budget.start(s.net, s.agent.id, "game", {})
    assert gateway_writes.writers(s.net, helpers) == [s.agent.id]
    budget.rotate = True
    assert gateway_writes.writers(s.net, helpers) == []


def test_the_app_does_its_part_of_a_reported_write(writing):
    s = writing
    seen = []
    progress = s.net.progress
    original = progress.rechecking
    progress.rechecking = {"game": object()}
    progress.foreground_changed = lambda slug, name="": seen.append((slug, name))
    try:
        manager = SimpleNamespace(record_agent=lambda *args: None)
        tool_reader.apply_report(s.net, manager, {"call": {
            "agent_id": s.agent.id, "agent_name": s.agent.name, "slug": "game", "name": "add_note", "call_id": "gw1",
            "arguments": {"text": "x", "function": "f"}, "content": "Noted.",
            "write": {"kind": "note", "function": "f", "function_id": 1}}})
        deadline = time.time() + 3
        while not seen and time.time() < deadline:
            time.sleep(0.02)
        assert seen == [("game", "f")]
        seen.clear()
        progress.rechecking = {}  # (no recheck running: nothing to tell)
        tool_reader.apply_report(s.net, manager, {"call": {
            "agent_id": s.agent.id, "agent_name": s.agent.name, "slug": "game", "name": "upvote_repair_example",
            "call_id": "gw2", "arguments": {"id": 1}, "content": "Upvoted repair example #1.",
            "write": {"kind": "vote", "example": 1, "added": True}}})
        time.sleep(0.2)
        assert seen == []
    finally:
        progress.rechecking = original
        del progress.__dict__["foreground_changed"]
    # usage is counted like any call
    usage = {r["name"]: r["calls"] for r in s.net.store.all("SELECT name,calls FROM agent_tool_usage")}
    assert usage.get("add_note", 0) >= 1 and usage.get("upvote_repair_example", 0) >= 1


# ------------------------------------------------------------------------------------ report_candidate_issue
import hashlib  # noqa: E402
import json  # noqa: E402

REASON = "The loop never resets the counter, so it reads uninitialized data \u2014 caf\u00e9 \u2713 \U0001f600."


def sha(source):
    return hashlib.sha256(source.encode()).hexdigest()


@pytest.fixture
def attempts(writing):
    """f: attempt 1 (score 10, the app's fixture), 2 (a long, packed source) and 3 (better)."""
    s = writing
    fn = s.net._function("f", "game")
    s.sources = ["int f(){return 1;}"]
    for score, source in ((7, "int f(){return 2; /* " + "x" * 700 + " */}"), (4, "int f(){return 3;}")):
        s.net._record(fn, s.agent, score, source, 1)
        s.sources.append(source)
    return s


def issue(s, **changes):
    arguments = {"function": "f", "revision": sha(s.sources[0])[:20], "issue": "uninitialized", "reason": REASON}
    arguments.update(changes)
    return arguments


def test_a_candidate_issue_is_recorded_exactly_as_the_app_records_it(attempts):
    s = attempts
    reply, saved, _ = both(s, "report_candidate_issue", issue(s))
    assert text_of(reply).startswith("Candidate issue recorded as a hypothesis, tied to revision " + sha(s.sources[0])[:20])
    record = json.loads(saved["settings"][0]["value"])[0]
    assert record["source_hash"] == sha(s.sources[0]) and record["structured"] is True
    assert saved["events"][-1]["kind"] == "investigation" and saved["events"][-1]["detail"] == "report_candidate_issue"
    wait_report(s, 1)
    assert s.reports[-1]["call"]["write"]["kind"] == "issue"


@pytest.mark.parametrize("which", ["packed", "best", "full_hash"])
def test_by_packed_source_best_source_or_full_hash(attempts, which):
    s = attempts
    revision = {"packed": sha(s.sources[1])[:20], "best": sha(s.sources[2])[:20], "full_hash": sha(s.sources[0])}[which]
    both(s, "report_candidate_issue", issue(s, revision=revision))


def test_with_a_linked_alternative_and_earlier_records(attempts):
    s = attempts
    fn = s.net._function("f", "game")
    both(s, "report_candidate_issue", issue(s, alternative_revision=sha(s.sources[2])[:20]))
    # the first record stays on the same hash and joins; another hash is kept beside it
    call(s.gateway.url, s.token, "report_candidate_issue", issue(s, alternative_revision=sha(s.sources[2])[:20]))
    both(s, "report_candidate_issue", issue(s, issue="other", reason="A different concern about the same candidate.",
                                             alternative_revision=sha(s.sources[1])[:20]))
    both(s, "report_candidate_issue", issue(s, revision=sha(s.sources[1])[:20], reason="Another candidate has a wrong store."))
    # the app's older shape (capture(): no `structured`, another key order) and a review state are kept as written
    key = "candidate-quality:" + str(fn["id"])
    older = [{"source_hash": "b" * 64, "warning": "older \u00e9", "agent": "x", "alternatives": [9], "review": "resume"},
             {"source_hash": sha(s.sources[2]), "warning": "w", "agent": "y", "alternatives": [1, 2, 3, 4], "review": "resume", "structured": True,
              "issue": "other", "corrected_attempt": 3}]
    with s.net.store.tx() as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(older)))
    both(s, "report_candidate_issue", issue(s, revision=sha(s.sources[2])[:20]))
    both(s, "report_candidate_issue", issue(s, revision=sha(s.sources[0])[:20]))
    both(s, "report_candidate_issue", issue(s, revision=sha(s.sources[1])[:20]))


ISSUE_DECLINES = [
    ("bad_issue", {"issue": "nonsense"}),
    ("short_reason", {"reason": "too short"}),
    ("long_reason", {"reason": "y" * 601}),
    ("upper_hex", {"revision": "A" * 20}),
    ("odd_length", {"revision": "a" * 21}),
    ("empty_revision", {"revision": ""}),
    ("unknown_revision", {"revision": "0" * 20}),
    ("same_alternative", {"alternative_revision": "same"}),
    ("unknown_alternative", {"alternative_revision": "1" * 20}),
    ("no_such_function", {"function": "nowhere"}),
    ("extra", {"project": "game"}),
]


@pytest.mark.parametrize("label,changes", ISSUE_DECLINES)
def test_a_candidate_issue_the_app_refuses_is_the_apps_to_answer(attempts, label, changes):
    s = attempts
    changes = {k: (sha(s.sources[0])[:20] if v == "same" else v) for k, v in changes.items()}
    arguments = issue(s, **changes)
    start = snapshot(s.net)
    from_app = call(s.app, s.token, "report_candidate_issue", arguments)
    restore(s.net, start)
    s.reached.clear()
    from_gateway = call(s.gateway.url, s.token, "report_candidate_issue", arguments)
    assert from_gateway == from_app
    assert s.reached in (["report_candidate_issue"], [])
    assert snapshot(s.net)["settings"] == start["settings"] or "recorded as a hypothesis" in text_of(from_app)


def test_without_a_claim_or_on_a_matched_function_the_app_answers(attempts):
    s = attempts
    fn = s.net._function("f", "game")
    for change in ("claim", "matched"):
        start = snapshot(s.net)
        with s.net.store.tx() as db:
            if change == "claim":
                db.execute("DELETE FROM claims WHERE function_id=?", (fn["id"],))
            else:
                db.execute("UPDATE functions SET status='matched', matched_source='int f(){return 1;}' WHERE id=?", (fn["id"],))
        s.reached.clear()
        from_gateway = call(s.gateway.url, s.token, "report_candidate_issue", issue(s))
        assert s.reached == ["report_candidate_issue"] and "Report a quality concern" in text_of(from_gateway)
        assert from_gateway == call(s.app, s.token, "report_candidate_issue", issue(s))
        assert snapshot(s.net)["settings"] == start["settings"]
        with s.net.store.tx() as db:  # (put it back for the next case)
            db.execute("UPDATE functions SET status='open', matched_source=NULL WHERE id=?", (fn["id"],))
            if change == "claim":
                s.net.claim_row(s.agent, "game", "f")


def test_records_it_cannot_copy_byte_for_byte_are_left_to_the_app(attempts):
    s = attempts
    fn = s.net._function("f", "game")
    key = "candidate-quality:" + str(fn["id"])
    with s.net.store.tx() as db:  # (written by hand, not by json.dumps: no way to keep it as it was)
        db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, '[{"source_hash":"' + "c" * 64 + '"}]'))
    s.reached.clear()
    from_gateway = call(s.gateway.url, s.token, "report_candidate_issue", issue(s))
    assert s.reached == ["report_candidate_issue"] and "recorded as a hypothesis" in text_of(from_gateway)


# ----------------------------------------------------------------------------------------------- release_function


def receipt_digest(**fields):
    payload = {"move_on": False, "needs": "", "next_experiment": None, "not_c": False, "notes": ""}
    payload.update(fields)
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


@pytest.fixture
def released(writing):
    """f no longer held by the helper: its claim lapsed, or it released it in some other way."""
    s = writing
    with s.net.store.tx() as db:
        db.execute("DELETE FROM claims")
    return s


def kept(saved):
    return {r["key"]: json.loads(r["value"]) for r in saved["settings"] if r["key"].startswith("release-receipts:")}


RELEASES = [
    {"function": "f"},
    {"function": "f", "notes": "Findings: the loop still differs."},
    {"function": "f", "notes": "  padded \u00e9 \u2713 and a \u001f", "move_on": True},
    {"function": "f", "notes": "multi\nline 'q' \"d\" \\b\\", "claim_token": ""},
    {"function": "f", "notes": "   "},
    {"function": "f", "notes": "x" * 5000, "needs": "  "},
]


@pytest.mark.parametrize("arguments", RELEASES)
def test_a_release_of_a_function_no_longer_held_is_answered_as_the_app_answers_it(released, arguments):
    s = released
    reply, saved, start = both(s, "release_function", arguments)
    wrote = bool(arguments.get("notes", "").strip())
    assert text_of(reply) == "f is already released from your claims. " + ("Findings saved. " if wrote else "") + "Claim another eligible function."
    assert len(saved["notes"]) == len(start["notes"]) + wrote
    receipts = kept(saved)
    assert len(receipts) == 2 and all(r[-1]["claim"] == "" and r[-1]["reply"] == text_of(reply) for r in receipts.values())
    wait_report(s, 1)
    report = s.reports[-1]["call"]
    assert report["name"] == "release_function" and report["write"]["kind"] == "release" and report["write"]["saved"] is True


def test_the_same_release_again_repeats_the_receipt_and_changes_nothing(released):
    s = released
    arguments = {"function": "f", "notes": "One finding."}
    call(s.gateway.url, s.token, "release_function", arguments)
    first = snapshot(s.net)
    s.reached.clear()
    again = call(s.gateway.url, s.token, "release_function", arguments)
    assert s.reached == [] and snapshot(s.net) == first
    assert again == call(s.app, s.token, "release_function", arguments)
    assert snapshot(s.net) == first
    # (a different request is its own: the receipts keep the last two of each kind)
    both(s, "release_function", {"function": "f", "notes": "Another."})
    both(s, "release_function", {"function": "f", "notes": "A third."})
    assert all(len(r) == 2 for r in kept(snapshot(s.net)).values())


def test_a_retry_with_the_claim_token_of_a_release_that_went_through_gets_its_answer(released):
    s = released
    fn = s.net._function("f", "game")
    key = f"release-receipts:{s.agent.id}:{fn['id']}:tool"
    earlier = [{"claim": "tok1", "request": receipt_digest(), "reply": "Released f. Your best attempt is kept. Call claim_function for a new one.\nCPU handoff queued: job 4."}]
    with s.net.store.tx() as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(earlier)))
    arguments = {"function": "f", "claim_token": "tok1"}
    reply, saved, start = both(s, "release_function", arguments)
    assert text_of(reply).startswith("Released f.") and snapshot(s.net)["settings"] == start["settings"]
    # (without a token the same request is the same release; another token is the app's refusal)
    both(s, "release_function", {"function": "f"})
    s.reached.clear()
    stale = call(s.gateway.url, s.token, "release_function", {"function": "f", "claim_token": "other"})
    assert s.reached == ["release_function"] and "stale" in text_of(stale)
    assert stale == call(s.app, s.token, "release_function", {"function": "f", "claim_token": "other"})


RELEASE_DECLINES = [
    ("not_c", {"function": "f", "notes": "no C makes it", "not_c": True}),
    ("needs", {"function": "f", "needs": "g"}),
    ("start_from", {"function": "f", "start_from": "int f(){return 1;}"}),
    ("next_experiment", {"function": "f", "next_experiment": {"revision": "a" * 20, "tried": "x", "changed": "y", "title": "z"}}),
    ("move_on_without_notes", {"function": "f", "move_on": True}),
    ("deep_permuter", {"function": "f", "notes": "Deep permuter: 3 tries"}),
    ("bookkeeping", {"function": "f", "notes": "User's max tries reached (3/3); best attempt retained."}),
    ("unknown_function", {"function": "nowhere"}),
    ("spaced_function", {"function": " f "}),
    ("another_token", {"function": "f", "claim_token": "never-issued"}),
    ("extra", {"function": "f", "project": "game"}),
]


@pytest.mark.parametrize("label,arguments", RELEASE_DECLINES)
def test_a_release_the_gateway_cannot_answer_exactly_is_the_apps(released, label, arguments):
    s = released
    start = snapshot(s.net)
    from_app = call(s.app, s.token, "release_function", arguments)
    by_app = snapshot(s.net)
    restore(s.net, start)
    s.reached.clear()
    from_gateway = call(s.gateway.url, s.token, "release_function", arguments)
    assert s.reached == ["release_function"], label
    assert from_gateway == from_app
    assert comparable(snapshot(s.net)) == comparable(by_app)


def test_a_release_is_the_apps_when_it_has_not_said_the_gateway_may(released):
    s = released
    route(s, writers=[])
    s.reached.clear()
    call(s.gateway.url, s.token, "release_function", {"function": "f"})
    assert s.reached == ["release_function"]


# ---------------------------------------------------------------------------- release_function of a held function

HANDOFF = ("\nCPU handoff queued: bounded repair trials on the saved C, no AI tokens. "
           "Further proposals remain for the deep pass.")


def whole(net):
    """Everything a release changes, without the ids and the clock."""
    def rows(sql):
        return [dict(r) for r in net.store.all(sql)]
    return {"notes": rows("SELECT * FROM notes ORDER BY id"), "events": rows("SELECT * FROM events ORDER BY id"),
            "claims": rows("SELECT * FROM claims ORDER BY function_id"),
            "abandons": rows("SELECT id,abandons FROM functions ORDER BY id"),
            "settings": rows("SELECT * FROM settings ORDER BY key")}


def put_back(net, saved):
    with net.store.tx() as db:
        for table in ("notes", "events", "claims", "settings"):
            db.execute(f"DELETE FROM {table}")
            for row in saved[table]:
                db.execute(f"INSERT INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))})", list(row.values()))
        for row in saved["abandons"]:
            db.execute("UPDATE functions SET abandons=? WHERE id=?", (row["abandons"], row["id"]))


def normal(saved):
    """What both sides must agree on: the rows without ids and clocks (the review state notes when it saw them)."""
    out = {}
    for table, rows in saved.items():
        kept = []
        for row in rows:
            row = {k: v for k, v in row.items() if k not in ("id", "created_at") or table == "abandons"}
            if table == "settings" and isinstance(row.get("value"), str) and row["key"].startswith("agent-review:"):
                state = json.loads(row["value"])
                for release in state.get("releases", []):
                    release.pop("at", None)
                row["value"] = json.dumps(state, sort_keys=True)
            kept.append(row)
        out[table] = kept
    return out


@pytest.fixture
def holding(writing, monkeypatch):
    """The helper holds f; the app's repair queue is a marker (a release would run the permuter's local repairs)."""
    from decompnet.app import release_repairs
    s = writing
    s.queued = []
    s.read = 0
    monkeypatch.setattr(release_repairs, "handoff", lambda net, slug, fn, *, plateau=False: s.queued.append((fn["name"], plateau)) or HANDOFF)
    return s


def work(s, scores):
    fn = s.net._function("f", "game")
    for n, score in enumerate(scores):
        s.net._record(fn, s.agent, score, f"int f(){{return {score};}} /* {n} */", 1)


def settled(s, count=1):
    """The gateway released: its report is read, and the app has applied its side effects."""
    from decompnet.app import gateway_writes as w
    manager = SimpleNamespace(record_agent=lambda *args: None)
    deadline = time.time() + 5
    while w.pending(s.net, "game") and time.time() < deadline:
        # (the app reads the gateway's reports: it applies what each says)
        while s.read < len(s.reports):
            tool_reader.apply_report(s.net, manager, s.reports[s.read])
            s.read += 1
        time.sleep(0.05)
    assert w.pending(s.net, "game") == []


def both_held(s, arguments, *, compare_text=True):
    """The app's release and the gateway's, from the same state: same reply, same rows, side effects applied once."""
    start = whole(s.net)
    from_app = call(s.app, s.token, "release_function", arguments)
    by_app = whole(s.net)
    queued_by_app = list(s.queued)
    put_back(s.net, start)
    s.queued.clear()
    s.reached.clear()
    from_gateway = call(s.gateway.url, s.token, "release_function", arguments)
    assert s.reached == [], "the app ran it"
    settled(s)
    by_gateway = whole(s.net)
    assert text_of(from_gateway) == text_of(from_app)
    assert from_gateway == from_app
    assert normal(by_gateway) == normal(by_app)
    assert s.queued == queued_by_app
    assert not any(r["key"].startswith("gateway-release:") for r in by_gateway["settings"])
    return text_of(from_gateway), by_gateway, start


def ready(s, extra=0):
    """Compiles without a better score up to the function's move-on number: a release goes through without move_on."""
    fn = s.net._function("f", "game")
    after = s.net.claim_progress(s.agent, fn)["after"]
    work(s, [20 + n for n in range(after + extra)])
    route(s)


def test_a_move_on_release_of_an_uncompiled_function_is_the_apps_release_exactly(holding):
    s = holding
    route(s)
    reply, saved, start = both_held(s, {"function": "f", "notes": "Gave up: out of ideas.", "move_on": True})
    assert reply.startswith("Released f. Your best attempt is kept. Your findings are saved for the next agent.")
    assert reply.endswith("claim another one.") and HANDOFF not in reply and s.queued == []
    assert saved["claims"] == [] and saved["notes"][-1]["text"].startswith("[Released without compiling it once;")
    assert [r["kind"] for r in saved["events"][len(start["events"]):]] == ["note", "release"]
    assert {r["id"]: r["abandons"] for r in saved["abandons"]}[1] == {r["id"]: r["abandons"] for r in start["abandons"]}[1] + 1


@pytest.mark.parametrize("arguments", [
    {"function": "f", "notes": "Stuck on the loop; the second block differs."},
    {"function": "f", "notes": "  padded caf\u00e9 \u2713  ", "claim_token": "token"},
    {"function": "f"},
    {"function": "f", "notes": "blocked: the asm here cannot be written in C (no pure C)"},
])
def test_a_release_the_app_would_let_through_is_the_apps_release_exactly(holding, arguments):
    s = holding
    ready(s)
    if arguments.get("claim_token") == "token":
        arguments = dict(arguments, claim_token=json.loads(text_of(call(s.app, s.token, "get_claims", {})))["claims"][0]["claim_token"])
    reply, saved, start = both_held(s, arguments)
    assert reply.startswith("Released f.") and HANDOFF in reply and "Claim the next function now" in reply
    assert s.queued == [("f", False)] and saved["claims"] == []
    receipts = {r["key"].rsplit(":", 1)[1]: json.loads(r["value"]) for r in saved["settings"] if r["key"].startswith("release-receipts:")}
    assert sorted(receipts) == ["function", "release", "tool"] and receipts["tool"][-1]["reply"] == reply
    assert receipts["release"][-1]["reply"].startswith("Released f. Your best attempt is kept.") and "Claim the next" not in receipts["release"][-1]["reply"]
    wait_report(s, 1)
    write = s.reports[-1]["call"]["write"]
    assert write["kind"] == "release" and write["held"] is True and write["effect"].startswith(f"gateway-release:{s.agent.id}:")


def test_the_stall_record_is_the_one_the_app_writes_and_a_concern_is_captured(holding):
    s = holding
    ready(s, extra=1)
    _, saved, _ = both_held(s, {"function": "f", "notes": "blocked by a $ra trick; cannot be written in C. The old C was wrong C: a counter is uninitialized."})
    keys = sorted(r["key"].split(":")[0] for r in saved["settings"])
    assert "agent-stall" in keys
    assert any(k.startswith("candidate-quality") for k in keys) and any(k.startswith("agent-review") for k in keys)


@pytest.mark.parametrize("why,change", [
    ("not_ready", None),
    ("a_try_since", "attempt"),
    ("a_better_score", "score"),
    ("a_token_that_isnt_the_claims", "token"),
    ("an_earlier_receipt", "receipt"),
    ("another_call_running", "busy"),
])
def test_what_moved_since_the_app_judged_it_is_the_apps_to_release(holding, why, change):
    s = holding
    arguments = {"function": "f", "notes": "Findings."}
    if why == "not_ready":
        work(s, [20])  # one compile of the move-on number: pushed back, once
        route(s)
    else:
        ready(s)
    if change == "attempt":
        work(s, [30])
    elif change == "score":
        with s.net.store.tx() as db:
            db.execute("UPDATE functions SET best_score=best_score-1")
    elif change == "token":
        arguments["claim_token"] = "not-the-lease"
    elif change == "receipt":
        fn = s.net._function("f", "game")
        with s.net.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (f"release-receipts:{s.agent.id}:{fn['id']}:tool", json.dumps(
                [{"claim": "old", "request": "0" * 64, "reply": "Released f."}])))
    start = whole(s.net)
    if change == "busy":
        threading.Timer(0.3, lambda: None).start()
        slow = threading.Thread(target=lambda: call(s.gateway.url, s.token, "get_function", {"function": "f", "section": "history"}))
        slow.start()
    s.reached.clear()
    from_gateway = call(s.gateway.url, s.token, "release_function", arguments)
    if change == "busy":
        slow.join()
        return  # (timing: whether the other call was still running is the gateway's; the exact answer is tested above)
    assert s.reached == ["release_function"], why
    from_app_state = whole(s.net)
    put_back(s.net, start)
    assert text_of(from_gateway) == text_of(call(s.app, s.token, "release_function", arguments)) or change == "receipt"
    assert normal(whole(s.net)) == normal(from_app_state) or change == "receipt"


def test_the_next_call_waits_for_the_side_effects_and_they_happen_once(holding, monkeypatch):
    from decompnet import claim_stalls
    from decompnet.app import gateway_writes as w
    s = holding
    ready(s)
    seen = []
    original = claim_stalls.released
    monkeypatch.setattr(claim_stalls, "released", lambda *a, **k: (seen.append(1), original(*a, **k))[1])
    monkeypatch.setattr(w, "applied", lambda *a, **k: None)  # (the report is never read: the record stays)
    s.reached.clear()
    call(s.gateway.url, s.token, "release_function", {"function": "f", "notes": "Findings."})
    assert s.reached == [] and len(w.pending(s.net, "game", s.agent.id)) == 1 and seen == []
    # a call that would otherwise be the gateway's own goes to the app, which applies the record first
    reply = call(s.gateway.url, s.token, "get_claims", {})
    assert s.reached == ["get_claims"] and seen == [1] and w.pending(s.net, "game") == []
    assert json.loads(text_of(reply))["claims"] == []
    # (and the helper's calls are the gateway's again)
    s.reached.clear()
    call(s.gateway.url, s.token, "get_claims", {})
    assert s.reached == []


def test_the_side_effects_are_applied_once_whoever_gets_there(holding, monkeypatch):
    from decompnet import claim_stalls
    from decompnet.app import gateway_writes as w
    s = holding
    ready(s)
    seen = []
    original = claim_stalls.released
    monkeypatch.setattr(claim_stalls, "released", lambda *a, **k: (seen.append(1), time.sleep(0.2), original(*a, **k))[2])
    monkeypatch.setattr(w, "applied", lambda *a, **k: None)
    call(s.gateway.url, s.token, "release_function", {"function": "f", "notes": "Findings."})
    key, = w.pending(s.net, "game")
    results = []
    threads = [threading.Thread(target=lambda: results.append(w.apply(s.net, "game", key))) for _ in range(4)]
    threads += [threading.Thread(target=w.settle, args=(s.net, s.agent.id, "game")), threading.Thread(target=w.sweep, args=(s.net, {"game"}))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    time.sleep(0.5)
    assert sorted(results) == [False, False, False, True] and seen == [1] and w.pending(s.net, "game") == []
    assert s.queued == [("f", False)]


def test_a_restart_and_a_replay_leave_the_same_end_state(holding, monkeypatch):
    """The app was down when the gateway released (nobody read its report): the next start applies the record; and the
    journal's replay of the same call is answered from the receipts, adding nothing."""
    from decompnet.app import gateway_writes as w
    s = holding
    ready(s)
    monkeypatch.setattr(w, "applied", lambda *a, **k: None)
    arguments = {"function": "f", "notes": "Findings.",
                 "claim_token": json.loads(text_of(call(s.app, s.token, "get_claims", {})))["claims"][0]["claim_token"]}
    first = call(s.gateway.url, s.token, "release_function", arguments)
    assert len(w.pending(s.net, "game")) == 1 and s.queued == []
    w.sweep(s.net, {"game"})  # (the routes' sweep, after a start)
    deadline = time.time() + 5
    while w.pending(s.net, "game") and time.time() < deadline:
        time.sleep(0.02)
    assert w.pending(s.net, "game") == [] and s.queued == [("f", False)]
    after = whole(s.net)
    replayed = call(s.app, s.token, "release_function", arguments)  # (what the journal sends again)
    assert replayed == first and whole(s.net) == after and s.queued == [("f", False)]


def test_the_gateways_replay_after_a_release_it_made_changes_nothing(holding):
    s = holding
    ready(s)
    arguments = {"function": "f", "notes": "Findings."}
    first = call(s.gateway.url, s.token, "release_function", arguments)
    settled(s)
    after = whole(s.net)
    again = call(s.gateway.url, s.token, "release_function", arguments)
    assert again == first and whole(s.net) == after


def test_the_routes_publish_what_a_release_is_judged_on(holding):
    from decompnet.app import gateway_writes as w
    s = holding
    ready(s)
    fn = s.net._function("f", "game")
    published = w.releases(s.net, {s.agent.id: "game"}, [s.agent.id])[str(s.agent.id)][str(fn["id"])]
    progress = s.net.claim_progress(s.agent, fn)
    assert published["ready"] is True and published["compiles"] == progress["compiles"] > 0
    assert (published["no_better"], published["after"], published["claimed_at"]) == (progress["no_better"], progress["after"], progress["claimed_at"])
    assert published["best"] == fn["best_score"] and published["abandons"] == fn["abandons"] and published["plateau"] is False


# ------------------------------------------------------------------------- a release nothing can help with


def boundary_report(s, status="open"):
    with s.net.store.tx() as db:
        db.execute("UPDATE projects SET config=json_set(config,'$.boundaries',json(?))",
                   (json.dumps([{"status": status, "function": "f", "reason": "the end of f is unclear"}]),))


@pytest.mark.parametrize("arguments", [{"function": "f", "notes": "The function end is unclear."}, {"function": "f"}])
def test_a_release_with_a_boundary_report_waiting_goes_through_untried_as_the_app_lets_it(holding, arguments):
    s = holding
    boundary_report(s)
    route(s)
    from decompnet.app import gateway_writes as w
    published = w.releases(s.net, {s.agent.id: "game"}, [s.agent.id])[str(s.agent.id)][str(s.net._function("f", "game")["id"])]
    assert published["ready"] is True and published["exempt"] is True and published["compiles"] == 0
    reply, saved, _ = both_held(s, arguments)
    assert reply.startswith("Released f.") and "You didn't compile it" in reply and saved["claims"] == []


def test_without_the_report_an_uncompiled_release_is_still_pushed_back(holding):
    s = holding
    route(s)
    s.reached.clear()
    reply = text_of(call(s.gateway.url, s.token, "release_function", {"function": "f", "notes": "Findings."}))
    assert s.reached == ["release_function"] and reply.startswith("Not released yet")


def test_a_report_closed_since_the_app_judged_it_is_the_apps_to_release(holding):
    s = holding
    boundary_report(s)
    route(s)
    boundary_report(s, "resolved")  # (the user answered it a moment later)
    s.reached.clear()
    reply = text_of(call(s.gateway.url, s.token, "release_function", {"function": "f", "notes": "Findings."}))
    assert s.reached == ["release_function"] and reply.startswith("Not released yet")


def test_the_health_report_counts_the_releases_the_gateway_made_and_the_ones_it_left(holding):
    import httpx
    s = holding
    boundary_report(s)
    route(s)
    health = lambda: httpx.get(s.gateway.url.replace("/mcp", "/health"), timeout=5).json()["releases"]
    before = health()
    call(s.gateway.url, s.token, "release_function", {"function": "f", "notes": "Findings."})
    settled(s)
    call(s.gateway.url, s.token, "release_function", {"function": "nowhere"})
    after = health()
    assert after["by_gateway"] == before["by_gateway"] + 1 and after["left_to_app"] == before["left_to_app"] + 1


# ------------------------------------------------------------------------- a fork's release


@pytest.fixture
def forking(holding, tmp_path, monkeypatch):
    """The held function is a fork project's. The fork engine is a stand-in with ForkEngine's release rules (its
    exemption from the build, the file it rewrites first, `attempt`), since a real one needs a built game."""
    from decompnet.network import Network
    s = holding
    s.exempt, s.rewrites, s.gave_up = None, [], []
    (tmp_path / "forkrepo").mkdir()
    with s.net.store.tx() as db:
        db.execute("UPDATE projects SET root=?, config=json_set(config,'$.kind','fork','$.platform','n64')", (str(tmp_path / "forkrepo"),))
    s.net.__dict__.pop("_fork_slugs", None)

    def release(agent, slug, function, notes, not_c=False, claim_token="", *, handoff=None, room_evidence=None):
        fn = s.net._function(function, slug)
        latest = s.net.project_store(slug).one("SELECT score FROM attempts WHERE function_id=? AND agent_id=? ORDER BY id DESC LIMIT 1", fn["id"], agent.id)
        if (fn["best_source"] and fn["status"] != "matched" and latest and latest["score"] is not None
                and fn["best_score"] is not None and latest["score"] > fn["best_score"]):
            s.rewrites.append(function)
        return Network.release(s.net, agent, function, notes, slug, not_c, claim_token=claim_token, handoff=handoff,
                               room_evidence=room_evidence)

    from decompnet.forks.project import ForkError

    def get(slug):
        raise ForkError("no build in a test")

    s.net.forks = SimpleNamespace(get=get, release=release, release_exempt=lambda slug, fn: s.exempt, release_hints=lambda slug, fn: [])
    s.net.rangechecks = SimpleNamespace(gave_up=lambda proj, fn: s.gave_up.append(fn["name"]))
    return s


def test_a_fork_release_nothing_can_help_with_goes_through_untried_as_the_apps_does(forking):
    s = forking
    s.exempt = "its unit has no source file"
    route(s)
    from decompnet.app import gateway_writes as w
    published = w.releases(s.net, {s.agent.id: "game"}, [s.agent.id])[str(s.agent.id)][str(s.net._function("f", "game")["id"])]
    assert published["ready"] is True and published["exempt"] is True and published["compiles"] == 0
    reply, saved, _ = both_held(s, {"function": "f", "notes": "No source file for its unit."})
    assert reply.startswith("Released f.") and saved["claims"] == []
    assert s.gave_up == [], "a fork's release has no range check"


def test_a_fork_release_the_rules_let_through_is_the_apps_release_exactly(forking):
    s = forking
    work(s, [12])  # (its one try is the best: nothing for the fork engine to put back)
    route(s)
    reply, saved, _ = both_held(s, {"function": "f", "notes": "Stuck on the loop.", "move_on": True})
    assert reply.startswith("Released f.") and HANDOFF in reply and s.queued == [("f", False)] and s.gave_up == []


def test_a_fork_without_the_exemption_is_still_pushed_back(forking):
    s = forking
    route(s)
    s.reached.clear()
    reply = text_of(call(s.gateway.url, s.token, "release_function", {"function": "f", "notes": "Findings."}))
    assert s.reached == ["release_function"] and reply.startswith("Not released yet")


def test_a_fork_release_that_first_rewrites_the_file_is_the_apps(forking):
    """The fork engine puts the best source back when the helper's last try scored worse: a file action only the app does."""
    s = forking
    s.exempt = "its unit has no source file"
    work(s, [10, 50])
    with s.net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='int f(){return 10;}'")
    route(s)
    s.reached.clear()
    reply = text_of(call(s.gateway.url, s.token, "release_function", {"function": "f", "notes": "Findings."}))
    assert s.reached == ["release_function"] and reply.startswith("Released f.") and s.rewrites == ["f"]


def test_a_fork_release_whose_latest_try_is_the_best_stays_native(forking):
    s = forking
    s.exempt = "its twin is hand-written assembly"
    work(s, [50, 10])
    with s.net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='int f(){return 10;}'")
    route(s)
    reply, saved, _ = both_held(s, {"function": "f", "notes": "Findings."})
    assert reply.startswith("Released f.") and s.rewrites == [] and saved["claims"] == []


def test_a_fork_function_nobody_holds_is_released_by_the_app(forking):
    s = forking
    s.exempt = "its unit has no source file"
    s.net.release(s.agent, "f", "", "game")  # (the claim goes)
    route(s)
    s.reached.clear()
    call(s.gateway.url, s.token, "release_function", {"function": "f", "notes": "Findings."})
    assert s.reached == ["release_function"]


# ------------------------------------------------------------------- release_and_continue of an automatic assignment

def token_free(text):
    """A reply without its claim tokens (each claim's own) and lease times."""
    import re
    return re.sub(r"lease expires in [^\n]*", "lease", re.sub(r"(?m)^claim_token: [0-9a-f]+$", "claim_token", text))


@pytest.fixture
def continuing(holding):
    """The helper is automatically assigned (it holds f) with a session that has room, and its next claim (g) is
    prepared."""
    from decompnet.app import automatic_assignment, claim_ahead, session_budget
    from decompnet.app.agents import Session
    s = holding
    with s.net.store.tx() as db:
        db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit,vram) "
                   "SELECT project_id,'g',size,n_insns,'open',unit,vram+0x100 FROM functions WHERE name='f'")
    session = Session("auto", "api", "Automatic worker", "game", s.agent.name, {"automatic_assignment": True})
    session.state = "working"
    automatic_assignment.bind(s.net, s.agent, session)
    s.budget = session_budget.start(s.net, s.agent.id, "game", session.options)
    s.net._claims_ahead = claim_ahead.Ahead(s.net, lambda: {s.agent.id: "game"})
    s.net._claims_ahead.tick()
    s.session = session
    return s


def test_release_and_continue_is_the_apps_release_and_next_assignment_exactly(continuing):
    """release_and_continue (461 calls in an hour, median 22 s, each waiting for the busy app) answered by the gateway:
    the release, then the next assignment claimed in the same transaction, with the reply and rows the app gives."""
    s = continuing
    ready(s)
    assert s.net._claims_ahead.routes()[str(s.agent.id)]["function"] == "g"
    assert str(s.agent.id) in tool_reader.routes(s.net, SimpleNamespace(assignments={s.agent.id: "game"}),
                                                 SimpleNamespace(data={}))["continuing"]
    arguments = {"function": "f", "notes": "Stuck on the loop; the second block differs."}
    start = whole(s.net)
    from_app = text_of(call(s.app, s.token, "release_and_continue", arguments))
    by_app = whole(s.net)
    assert "Automatic assignment:" in from_app and s.budget.assignments == 1
    put_back(s.net, start)
    s.budget.assignments = 0
    s.queued.clear()
    s.reached.clear()
    route(s)
    from_gateway = text_of(call(s.gateway.url, s.token, "release_and_continue", arguments))
    assert s.reached == [], "the app ran it"
    settled(s)
    by_gateway = whole(s.net)
    assert token_free(from_gateway) == token_free(from_app)
    assert "being recorded" not in from_gateway
    # the token in the receipt is the claim's own: get_claims (the app's) gives the same
    claims = json.loads(text_of(call(s.app, s.token, "get_claims", {})))["claims"]
    assert [c["function"] for c in claims] == ["g"] and f"claim_token: {claims[0]['claim_token']}" in from_gateway
    claimed = lambda saved: [(r["function_id"], r["agent_id"]) for r in saved["claims"]]  # noqa: E731
    assert claimed(by_gateway) == claimed(by_app)
    rows = lambda saved: {k: v for k, v in normal(saved).items() if k != "claims"}  # noqa: E731
    assert rows(by_gateway) == rows(by_app)
    assert s.budget.assignments == 1


def test_release_and_continue_is_the_apps_when_the_session_has_no_room_or_the_next_is_taken(continuing):
    s = continuing
    ready(s)
    other, _ = s.net.local_agent("other")
    s.net.claim_row(other, "game", "g")
    route(s)
    s.reached.clear()
    call(s.gateway.url, s.token, "release_and_continue", {"function": "f", "notes": "Findings."})
    assert s.reached == ["release_and_continue"]


def test_only_automatic_helpers_with_room_continue(continuing):
    s = continuing
    helpers = {s.agent.id: "game"}
    assert gateway_writes.continuing(s.net, helpers) == [s.agent.id]
    assert gateway_writes.writers(s.net, helpers) == []
    s.budget.calls = s.budget.tool_limit - 2
    assert gateway_writes.continuing(s.net, helpers) == []
    s.budget.calls = 0
    s.session.stop.set()
    assert gateway_writes.continuing(s.net, helpers) == []
