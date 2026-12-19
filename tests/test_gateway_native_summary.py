"""get_function's summary of an open function answered by the MCP gateway itself (gateway/src/native/summary.rs), byte
for byte as the app's endpoint answers it, hints included: the stub line, the closer attempt under another compiler
profile (kept, or a compiler_experiments record in the project's database or its sidecar) and the neighbours'
level (the family's levels come in the routes; a compiler they don't list is the app's)."""
import hashlib
import json
import time

import pytest

from decompnet.app import compiler_trial_storage, mcp_gateway, profile_attempts
from tests.test_gateway_native import setup  # noqa: F401  (the fixture)
from tests.test_gateway_native_more import answers, world  # noqa: F401  (the fixture)

pytestmark = pytest.mark.skipif(mcp_gateway.built() is None,
                                reason="the gateway isn't built (cargo build --release in gateway/)")


def summary(s, name, native=True):
    reply = answers(s, "get_function", {"function": name})
    assert not reply["result"].get("isError"), reply
    assert s.reached == ([] if native else ["get_function"]), name
    return reply["result"]["content"][0]["text"]


def changed(s):
    s.gateway.changed()
    time.sleep(0.3)


def row(s, name):
    return s.net._function(name, "game")


COMPILER = {"toolchain": "gcc-2.7.2-kmc", "flags": ["-G0", "-O2"]}


def compiler(s, **settings):
    """The project's default compiler (the game fixture has none: compiler_for raises, which the hints answer too)."""
    with s.net.store.tx() as db:
        db.execute("UPDATE projects SET config=json_patch(config,?) WHERE slug='game'",
                   (json.dumps({"compiler": COMPILER, **settings}),))
    changed(s)


@pytest.mark.parametrize("name", ["f", "g", "h", "k", "far", "m"])
def test_an_open_function_without_hints_is_the_gateways(world, name):  # noqa: F811
    assert "instructions; saved historical score" in summary(world, name)


def test_the_stub_line_for_the_saved_best_it_was_measured_on(world):  # noqa: F811
    s = world
    source = "int g(void) {\n    return 2;\n}\n"
    fn = row(s, "g")
    with s.net.store.tx() as db:
        db.execute("UPDATE functions SET best_source=?, best_score=900 WHERE id=?", (source, fn["id"]))
        db.execute("INSERT INTO settings VALUES(?,?)", (f"stub-candidate:{fn['id']}", json.dumps(
            {"source": hashlib.sha256(source.encode()).hexdigest(), "found": [3, 12345]})))
    changed(s)
    assert "emits 3 of the target's 12,345 instructions" in summary(s, "g")
    with s.net.store.tx() as db:  # (measured on another text: no line)
        db.execute("UPDATE functions SET best_source=? WHERE id=?", (source + "\n", fn["id"]))
    assert "stub" not in summary(s, "g")
    with s.net.store.tx() as db:  # (a long saved best, kept compressed)
        long = source + "/* padding */\n" * 60
        db.execute("UPDATE functions SET best_source=? WHERE id=?", (long, fn["id"]))
        db.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps(
            {"source": hashlib.sha256(long.encode()).hexdigest(), "found": [1, 2]}), f"stub-candidate:{fn['id']}"))
    assert "emits 1 of the target's 2 instructions" in summary(s, "g")
    with s.net.store.tx() as db:  # (what Python reads another way: the app's)
        db.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps(
            {"source": hashlib.sha256(long.encode()).hexdigest(), "found": [1.5, 2]}), f"stub-candidate:{fn['id']}"))
    summary(s, "g", native=False)


def test_the_closer_attempt_kept_under_another_profile(world):  # noqa: F811
    s = world
    compiler(s)
    proj = s.net.project_row("game")
    with s.net.store.tx() as db:
        db.execute("UPDATE functions SET best_score=40 WHERE name IN ('g','h')")
        db.execute("UPDATE functions SET target=? WHERE name='h'", (b"\x00\x01\x02\x03" * 8,))
    profile_attempts.keep(s.net, proj, row(s, "g"), "other-cc", ["-O1", "-g"], 7, "int g(void) { return 2; }")
    profile_attempts.keep(s.net, proj, row(s, "h"), "other-cc", [], 50, "int h(void) { return 3; }")  # (not closer)
    changed(s)
    assert "A closer attempt (score 7) is kept under other-cc -O1 -g:" in summary(s, "g")
    assert "closer attempt" not in summary(s, "h")
    profile_attempts.keep(s.net, proj, row(s, "h"), "other-cc", [], 30, "int h(void) { return 3; }")
    assert "A closer attempt (score 30) is kept under other-cc :" in summary(s, "h")
    with s.net.store.tx() as db:  # (a new target: the kept score means nothing now)
        db.execute("UPDATE functions SET target=? WHERE name='h'", (b"\x00" * 32,))
    assert "closer attempt" not in summary(s, "h")


def trial(s, fn, key, record, created, sidecar=False):
    store = s.net.project_store(fn["project_id"])
    target = compiler_trial_storage.sidecar(store, create=True) if sidecar else store
    with target.tx() as db:
        if not sidecar and not compiler_trial_storage.legacy_table(store):
            compiler_trial_storage.install_table(db, legacy=True)
        db.execute("INSERT OR REPLACE INTO compiler_trial_evidence VALUES(?,?,?,?,?,?)",
                   (key, fn["project_id"], fn["id"], 1, record if isinstance(record, str) else json.dumps(record),
                    created))


def test_the_closer_attempt_from_compiler_experiments(world):  # noqa: F811
    s = world
    fn = row(s, "k")
    compiler(s)
    own = COMPILER
    with s.net.store.tx() as db:
        db.execute("UPDATE functions SET best_score=100 WHERE id=?", (fn["id"],))
    base = {"agent": 1, "source": "int k(void) { return 1; }"}
    trial(s, fn, "a", {**base, "compiler": "cc-a", "flags": "-O1", "result": {"score": 60}}, 1.0)
    with s.net.store.tx() as db:  # (without a default compiler, compiler_for raises in the app: its error)
        db.execute("UPDATE projects SET config=json_remove(config,'$.compiler') WHERE slug='game'")
    changed(s)
    answers(s, "get_function", {"function": "k"})
    assert s.reached == ["get_function"]
    compiler(s)
    trial(s, fn, "b", "not json", 2.0)
    trial(s, fn, "c", {**base, "compiler": "cc-b", "result": {"score": 60}}, 3.0)  # (a tie: the first stays)
    trial(s, fn, "d", {**base, "compiler": own["toolchain"], "flags": " ".join(own.get("flags") or []),
                       "result": {"exact": True}}, 4.0)  # (its own profile: not another's)
    trial(s, fn, "e", ["a list"], 5.0)
    trial(s, fn, "f", {**base, "compiler": "cc-c", "result": "x"}, 6.0)
    trial(s, fn, "g", {**base, "compiler": "cc-d", "source": "  ", "result": {"score": 1}}, 7.0)
    trial(s, fn, "h", {**base, "result": {"score": 1}}, 8.0)  # (no compiler)
    changed(s)
    assert "A closer attempt (score 60) is kept under cc-a -O1:" in summary(s, "k")
    trial(s, fn, "i", {**base, "compiler": "cc-e", "flags": "-O3  -G0", "result": {"score": 20}}, 9.0, sidecar=True)
    assert "A closer attempt (score 20) is kept under cc-e -O3 -G0:" in summary(s, "k")
    trial(s, fn, "a", {**base, "compiler": "cc-a", "flags": "-O1", "result": {"exact": 1}}, 1.0, sidecar=True)
    assert "A closer attempt (score 0) is kept under cc-a -O1:" in summary(s, "k")  # (the sidecar's row wins)
    trial(s, fn, "z", {**base, "compiler": "cc-f", "result": {"score": 2.5}}, 10.0, sidecar=True)
    summary(s, "k", native=False)  # (a score Python would print and compare as a float: the app's)
    trial(s, fn, "z", '{"compiler": "cc-f", "source": "int k;", "result": {"score": NaN}}', 10.0, sidecar=True)
    summary(s, "k", native=False)  # (a text only Python reads)


def neighbours(s, levels):
    """Matched functions after `h` (offset 0x4000), each with a profile of its own at the given level."""
    compiler(s)
    proj = s.net.project_row("game")
    cfg = json.loads(proj["config"])
    profiles = cfg.setdefault("function_compilers", {})
    with s.net.store.tx() as db:
        for i, level in enumerate(levels):
            vram, offset = 0x80010000 + 0x100 * i, 0x4100 + 0x100 * i
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,vram,unit,rom_offset,best_score,asm) "
                       "VALUES(?,?,8,2,'matched',?,'src/café.c',?,0,'')", (proj["id"], f"n{i}", vram, offset))
            if level:
                profiles[f"{offset}:{vram}"] = {"vram": vram, "toolchain": cfg["compiler"]["toolchain"],
                                                "flags": [*(f for f in cfg["compiler"].get("flags") or []
                                                            if not f.startswith("-O")), level]}
        db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), proj["id"]))
    changed(s)


def test_no_neighbours_level_when_they_do_not_agree(world):  # noqa: F811
    neighbours(world, ["-O1"] * 5 + ["-O3"] * 4 + [None] * 3)
    assert "nearest matched neighbours" not in summary(world, "h")


def test_the_neighbours_level_is_the_gateways(world):  # noqa: F811
    neighbours(world, ["-O1"] * 8 + [None] * 4)
    text = summary(world, "h")
    assert "8 of its 8 nearest matched neighbours use -O1, not its own level (no draft judged there yet)" in text


@pytest.mark.parametrize("feedback", [{"score": 370, "text": "m2c", "level": "-O1", "count": 8, "of": 8},
                                      {"score": None}, {}, "not json"])
def test_the_neighbours_level_with_what_a_draft_there_scored(world, feedback):  # noqa: F811
    from decompnet.app import neighbour_levels
    s = world
    neighbours(s, ["-O1"] * 8 + [None] * 4)
    fn = row(s, "h")
    signature = neighbour_levels._signature(fn, {"toolchain": COMPILER["toolchain"], "flags": ["-G0", "-O1"]})
    with s.net.project_store("game").tx() as db:
        db.execute("INSERT INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(?,?,'tried','',?)",
                   (fn["id"], signature, feedback if isinstance(feedback, str) else json.dumps(feedback)))
    # (a record serde can't read may be one Python can, NaN say: the app reads it)
    text = summary(s, "h", native=feedback != "not json")
    said = ("a draft there scores 370" if feedback and feedback != "not json" and feedback.get("score")
            else "a draft there scores None" if isinstance(feedback, dict) and feedback else "no draft judged there yet")
    assert f"use -O1, not its own level ({said})" in text


def test_the_neighbours_level_of_a_compiler_the_routes_do_not_list_is_the_apps(world, monkeypatch):  # noqa: F811
    from decompnet.app import tool_reader
    monkeypatch.setattr(tool_reader, "_levels", lambda: {})
    world.net.__dict__.pop("_route_parts", None)
    neighbours(world, ["-O1"] * 8 + [None] * 4)
    assert "8 of its 8 nearest matched neighbours use -O1" in summary(world, "h", native=False)


def test_a_level_the_family_does_not_have_gives_no_line(world):  # noqa: F811
    neighbours(world, ["-Og"] * 8 + [None] * 4)  # (GCC's levels in the flag search: -O0 to -O3 and -Os)
    assert "nearest matched neighbours" not in summary(world, "h")


def test_settings_python_reads_another_way_are_the_apps(world):  # noqa: F811
    s = world
    neighbours(s, ["-O1"] * 3)
    assert "neighbours" not in summary(s, "far")  # (no offset: the first profile named after it, by address)
    compiler(s, function_compilers={"a": {"function": "far", "vram": 0x80005000, **COMPILER},
                                    "b": {"function": "far", "vram": 0x80005000, "toolchain": "x", "flags": []}})
    summary(s, "far", native=False)  # (two of them: which one comes first is the settings' order)
    compiler(s, function_compilers=None, compiler_ranges=[{"start": "x", "end": 1}])
    assert "neighbours" not in summary(s, "h")  # (a range Python can't compare: it raises, and the line is left out)
