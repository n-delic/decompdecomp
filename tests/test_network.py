import platform
import shutil
import sys
from pathlib import Path

import pytest

from decompnet.compiler import SourceRejected, check_source
from decompnet.network import Network, NetworkError

from .handmade import import_project
from .solutions import SOLUTIONS, WRONG_CLAMP

DEMO = Path(__file__).resolve().parent.parent / "projects" / "demo"
# projects/demo is a toy x86-64 game built with the computer's own gcc into ELF objects: Linux only, on an x86-64
# PC (an ARM computer's gcc makes ARM64 objects, which decompdecomp doesn't read)
HOST_GCC = (sys.platform == "linux" and platform.machine().lower() in ("x86_64", "amd64")
            and shutil.which("gcc") is not None)
needs_host_gcc = pytest.mark.skipif(not HOST_GCC, reason="projects/demo needs a Linux gcc (x86-64 ELF)")


@pytest.fixture
def net(tmp_path):
    if not HOST_GCC:
        pytest.skip(needs_host_gcc.kwargs["reason"])
    n = Network(tmp_path / "test.db")
    import_project(n.store, DEMO, log=lambda *_: None)
    return n


@pytest.fixture
def agents(net):
    a = net.authenticate(net.register_agent("alice-claude", "alice"))
    b = net.authenticate(net.register_agent("bob-claude", "bob"))
    return a, b


def status_of(net, name):
    return net.store.one("SELECT status FROM functions WHERE name=?", name)["status"]


def test_check_source_blocks_cheats():
    for bad in ['void f(void){ asm("nop"); }', "#pragma GLOBAL_ASM(\"x.s\")", "#include <stdio.h>",
                'INCLUDE_ASM("asm", f);', '#include "../../etc/passwd"', "void f(void){ __asm__ volatile(\"\"); }"]:
        with pytest.raises(SourceRejected):
            check_source(bad)
    check_source('// this used to be asm\nint f(void) { const char *s = "asm"; return 0; }')


def test_every_solution_matches(net, agents):
    alice, _ = agents
    for name, src in SOLUTIONS.items():
        out = net.compile_and_diff(alice, name, src)
        assert "MATCH" in out, f"{name}:\n{out}"
        assert status_of(net, name) == "matched"


def test_wrong_attempt_gets_scored_diff(net, agents):
    alice, _ = agents
    out = net.compile_and_diff(alice, "clamp_s32", WRONG_CLAMP)
    assert out.startswith("score ")
    assert "TARGET" in out and "YOURS" in out
    assert status_of(net, "clamp_s32") == "open"
    assert net.store.one("SELECT best_score FROM functions WHERE name='clamp_s32'")["best_score"] > 0


def test_compile_error_and_rejection_are_reported(net, agents):
    alice, _ = agents
    assert "COMPILE ERROR" in net.compile_and_diff(alice, "abs_s32", "s32 abs_s32(s32 v) { return v +; }")
    assert "inline assembly" in net.compile_and_diff(alice, "abs_s32", 's32 abs_s32(s32 v) { asm("nop"); return v; }')
    assert "no function named" in net.compile_and_diff(alice, "abs_s32", "s32 other(s32 v) { return v; }")


def test_claims_are_exclusive_and_scheduler_spreads_work(net, agents):
    alice, bob = agents
    a = net.claim(alice)
    b = net.claim(bob)
    fa = a.splitlines()[0].split("/")[-1]
    fb = b.splitlines()[0].split("/")[-1]
    assert fa != fb
    assert fa == "abs_s32"  # easiest first
    with pytest.raises(NetworkError, match="claimed by alice-claude"):
        net.compile_and_diff(bob, fa, SOLUTIONS["abs_s32"])
    with pytest.raises(NetworkError, match="you already hold"):
        net.claim(bob, function=fa)
    net.release(bob, fb, "")
    with pytest.raises(NetworkError, match="claimed by alice-claude"):
        net.claim(bob, function=fa)
    # holding a claim: asking again returns the same function
    assert net.claim(alice).splitlines()[0] == a.splitlines()[0]


def test_release_hands_off_best_attempt_and_notes(net, agents):
    alice, bob = agents
    net.compile_and_diff(alice, "clamp_s32", WRONG_CLAMP)
    net.release(alice, "clamp_s32", "branch order is hi-first in my try; target checks lo first (signed jl)")
    brief = net.claim(bob, function="clamp_s32")
    assert "Best attempt so far" in brief and "(u32)v" in brief
    assert "target checks lo first" in brief
    assert "MATCH" in net.compile_and_diff(bob, "clamp_s32", SOLUTIONS["clamp_s32"])


@needs_host_gcc
def test_expired_claims_are_reclaimable(tmp_path):
    net = Network(tmp_path / "t.db", claim_ttl=-1)  # every claim is born expired
    import_project(net.store, DEMO, log=lambda *_: None)
    alice = net.authenticate(net.register_agent("a"))
    bob = net.authenticate(net.register_agent("b"))
    net.claim(alice, function="abs_s32")
    assert "MATCH" in net.compile_and_diff(bob, "abs_s32", SOLUTIONS["abs_s32"])


def test_context_edits_are_regression_tested(net, agents):
    alice, _ = agents
    net.compile_and_diff(alice, "player_take_damage", SOLUTIONS["player_take_damage"])
    net.compile_and_diff(alice, "entity_update_physics", SOLUTIONS["entity_update_physics"])

    # Changing the Entity layout would silently break matched code -> rejected
    out = net.edit_context(alice, "demo", "/* 0x04 */ s32 x;", "/* 0x04 */ s16 x;", "x is s16?")
    assert "REJECTED" in out and "entity_update_physics" in out
    assert "version 1" in net.get_context("demo")

    # Adding a prototype is safe -> accepted
    out = net.edit_context(alice, "demo", "", "s32 entity_default_hp(s16 type);", "add proto")
    assert "now v2" in out

    # Renaming a field rewrites matched sources too, and they keep matching
    out = net.rename_symbol(alice, "demo", "unk_1C", "hp", "player hp")
    assert "renamed" in out, out
    assert "g_player.hp" in net.store.one("SELECT matched_source FROM functions WHERE name='player_take_damage'")[0]
    assert "s32 hp;" in net.get_context("demo")


def test_scratch_compiles_on_matched_functions_give_no_credit(net, agents):
    alice, bob = agents
    net.compile_and_diff(alice, "abs_s32", SOLUTIONS["abs_s32"])
    out = net.compile_and_diff(bob, "abs_s32", SOLUTIONS["abs_s32"])
    assert "scratch" in out
    row = net.store.one("SELECT a.name FROM functions f JOIN agents a ON a.id=f.matched_agent_id WHERE f.name='abs_s32'")
    assert row["name"] == "alice-claude"


def test_auth(net):
    with pytest.raises(NetworkError):
        net.authenticate("dn_nope")
    with pytest.raises(NetworkError):
        net.register_agent("bad name!")


def test_removing_a_project_removes_everything_in_it(net, agents):
    alice, bob = agents
    net.compile_and_diff(alice, "abs_s32", SOLUTIONS["abs_s32"])
    net.add_note(alice, "demo", "abs is a branchless cmov", "abs_s32")
    net.add_note(bob, "demo", "project-wide tip")
    net.claim(bob)
    assert net.remove_project("demo") == 13
    for table in ("projects", "functions", "attempts", "notes", "events", "context_versions"):
        assert net.store.one(f"SELECT COUNT(*) AS n FROM {table}")["n"] == 0, table


def test_give_ups_are_recounted_once_without_decomp_wtfs_own_expiries(tmp_path):
    """Before 0.10.4 the autopilot's leftover claims counted as agents giving up (see test_forks): opening the
    database counts each function's give-ups again from releases and agents' own expired claims."""
    import sqlite3

    from decompnet.store import Store

    path = tmp_path / "old.db"
    Store(path)
    db = sqlite3.connect(path)
    db.execute("DELETE FROM settings WHERE key='abandons_recounted'")  # a database from before
    db.execute("INSERT INTO agents(id,name,token_hash,created_at) VALUES(1,'autopilot','x',0),(2,'claude-1','y',0)")
    db.execute("INSERT INTO projects(id,slug,root,config) VALUES(1,'p','/','{}')")
    db.execute("INSERT INTO functions(project_id,name,abandons) VALUES(1,'f',5),(1,'g',3)")
    for agent, kind, fn in [(1, "expired", "f"), (1, "expired", "f"), (2, "release", "f"), (1, "expired", "g"),
                            (2, "expired", "g"), (2, "release", "g")]:
        db.execute("INSERT INTO events(project_id,agent_id,kind,detail,created_at) VALUES(1,?,?,?,0)", (agent, kind, fn))
    db.commit()
    db.close()
    store = Store(path)
    assert {r["name"]: r["abandons"] for r in store.all("SELECT name, abandons FROM functions")} == {"f": 1, "g": 2}
    with store.tx() as tx:
        tx.execute("UPDATE functions SET abandons=7 WHERE name='f'")
    assert Store(path).one("SELECT abandons FROM functions WHERE name='f'")["abandons"] == 7  # once only


def test_big_functions_get_more_compiles_before_the_nudge_to_move_on(net, agents):
    alice, _ = agents
    fn = net.store.one("SELECT id FROM functions WHERE name='clamp_s32'")
    with net.store.tx() as db:
        for score in (50, 60, 60, 70, 80, 90, 95):
            db.execute("INSERT INTO attempts(function_id,agent_id,score,compiled,source,created_at) VALUES(?,?,?,?,?,?)",
                       (fn["id"], alice.id, score, 1, "x", 0))
    from decompnet.network import stall_budget

    small = stall_budget(net.store.one("SELECT n_insns FROM functions WHERE id=?", fn["id"])["n_insns"])
    assert small < 6
    assert f"⏭ Move on: no better in 6/{small} compiles (move on at {small})" in net.stall_note(fn["id"], alice.id)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET n_insns=300 WHERE id=?", (fn["id"],))
    # a big one: not before 10, and every result still says where it stands
    assert net.stall_note(fn["id"], alice.id).strip() == "Move-on count: no better in 6/10 compiles (move on at 10)."


def test_the_guide_gives_the_compile_budget_compile_and_diff_keeps():
    """The guide said "stuck after ~20 compiles" while compile_and_diff nudged after 4; later the prompt said "3 ... up
    to 10" and agents guessed which number was theirs. The prompt and guides now point at the function's own number,
    which the brief names."""
    from decompnet import network
    from decompnet.app import tools

    said = network.stall_budget_text()
    assert said in " ".join(tools.guide_text("workflow").split())
    assert "up to 10" not in said and "move on at" in said
    for topic in ("workflow", "fork", "similarity"):
        assert "3 compiles in a row" not in " ".join(tools.guide_text(topic).split()), topic
    assert network.stall_budget(1000) == network.STALL_BUDGET_BIGGEST
    fn = {"n_insns": 100}
    assert f"move on after {network.stall_budget(100)} compiles in a row" in network.move_on_brief(fn)


def test_a_transaction_inside_another_joins_it(tmp_path):
    """The room's sync saves hundreds of the host's matches and notes in one transaction: each function that saves
    one opens its own, which used to be an error and now commits (or rolls back) with the outer one."""
    from decompnet.store import Store

    store = Store(tmp_path / "s.db")
    with store.tx() as db:
        db.execute("INSERT INTO settings(key, value) VALUES('a', '1')")
        with store.tx() as inner:
            inner.execute("INSERT INTO settings(key, value) VALUES('b', '2')")
        assert store.one("SELECT 1 FROM settings WHERE key='b'")  # seen from inside, not yet committed
    assert store.one("SELECT COUNT(*) AS n FROM settings WHERE key IN ('a', 'b')")["n"] == 2
    with pytest.raises(RuntimeError):
        with store.tx() as db:
            db.execute("INSERT INTO settings(key, value) VALUES('c', '3')")
            with store.tx() as inner:
                inner.execute("INSERT INTO settings(key, value) VALUES('d', '4')")
            raise RuntimeError
    assert store.one("SELECT 1 FROM settings WHERE key IN ('c', 'd')") is None  # both rolled back together
    with store.tx() as db:  # and the next transaction starts clean
        db.execute("INSERT INTO settings(key, value) VALUES('e', '5')")
    assert store.one("SELECT 1 FROM settings WHERE key='e'")


def test_the_database_waits_for_the_disk_only_at_checkpoints(tmp_path):
    """synchronous=NORMAL in WAL mode: a commit isn't a forced write to the SSD (store.SYNCHRONOUS)."""
    from decompnet.store import Store

    store = Store(tmp_path / "app.db")
    assert store.conn.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
    assert store.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"

def test_a_function_is_found_by_its_address_from_an_index(tmp_path):
    """The room looks up a function by address for every match the host sends. Without an index each lookup read
    every function's assembly: 89 ms for 18,800 functions, hours for a room that has to catch up."""
    from decompnet.store import Store

    store = Store(tmp_path / "s.db")
    plan = store.all("EXPLAIN QUERY PLAN SELECT id, status FROM functions WHERE project_id=? AND vram=?", 1, 0x100000)
    assert "idx_functions_vram" in " ".join(str(r[3]) for r in plan)


def test_a_note_is_found_by_its_function_and_text_from_an_index(tmp_path):
    """A room's host sends every note it has, and each is saved only when the function doesn't have it: without an
    index that look-up read every note saved so far, 3 ms each at 7,000 notes."""
    from decompnet.store import Store

    store = Store(tmp_path / "s.db")
    plan = store.all("EXPLAIN QUERY PLAN SELECT 1 FROM notes WHERE project_id=? AND text=? AND function_id IS ?", 1, "x", 5)
    assert "idx_notes_lookup" in " ".join(str(r[3]) for r in plan)


def _headers(net, versions):
    """A project with these (unit, header) versions, in order, and a second project with no header at all."""
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Game','.','{}')").lastrowid
        db.execute("INSERT INTO projects(slug,name,root,config) VALUES('bare','Bare','.','{}')")
        for version, (unit, header) in enumerate(versions, 1):
            db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) VALUES(?,?,?,0,?)",
                       (pid, version, header, unit))
    return pid


def test_the_latest_header_is_the_same_row_the_old_query_gave(tmp_path):
    """_context looks the unit's header up, then the project-wide one, in an index: the row must be the one the
    single query that sorted every version gave, for a unit with its own header, one without, and no header at all."""
    net = Network(tmp_path / "t.db")
    versions = [("" if n % 3 else "a.c", f"header {n}") for n in range(300)] + [("", "last project-wide")]
    pid = _headers(net, versions)
    bare = net.store.one("SELECT id FROM projects WHERE slug='bare'")["id"]

    def old(project_id, unit):
        unit = unit or ""
        return net.store.one("SELECT * FROM context_versions WHERE project_id=? AND unit IN (?, '') "
                             "ORDER BY unit=? DESC, version DESC LIMIT 1", project_id, unit, unit)

    for unit in ("", None, "a.c", "b.c"):
        assert tuple(net._context(pid, unit)) == tuple(old(pid, unit))
        assert net._context(bare, unit) is None and old(bare, unit) is None
    assert net._context(pid, "a.c")["header"] == "header 297"  # the unit's newest, though project-wide ones are newer
    assert net._context(pid, "b.c")["header"] == net._context(pid)["header"] == "last project-wide"
    assert tuple(net._context(pid, "a.c", "unit,version")) == ("a.c", 298)


def test_header_versions_are_read_from_an_index(tmp_path):
    """A busy project has thousands of header versions, each the whole header: the latest one, the units that have
    one and their newest versions are found in the index on (project_id, unit, version), not by reading every
    version (and `unit` comes after the header's text in the row, so all of it)."""
    net = Network(tmp_path / "t.db")
    pid = _headers(net, [("", "int a;"), ("a.c", "int b;")])
    seen = []
    net.store.conn.set_trace_callback(seen.append)
    with net.store.tx() as db:  # (inside a transaction reads go through this connection, so the trace sees them)
        net._context(pid, "b.c")
        net._context(pid, "a.c", "unit,version")
        net._unit_contexts(pid)
        net._latest_version(db, pid, "a.c")
        net._next_version(db, pid)
    net.store.conn.set_trace_callback(None)
    queries = [q for q in seen if "FROM context_versions" in q]
    # app/progress.py, a restore: the units it has, read inside a transaction every other write waits for
    queries.append(f"SELECT DISTINCT unit FROM context_versions WHERE project_id={pid}")
    assert len(queries) == 7
    for query in queries:
        plan = " ".join(str(r[3]) for r in net.store.all("EXPLAIN QUERY PLAN " + query))
        assert "SCAN" not in plan and "TEMP B-TREE" not in plan, (query, plan)
        if "SELECT *" not in query:  # (only _context with every column reads the row itself)
            assert "COVERING INDEX" in plan, (query, plan)
        else:
            assert "idx_context_latest" in plan, (query, plan)
