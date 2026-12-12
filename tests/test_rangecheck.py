"""Range checks: a suggested compiler range is tested on its neighbours before it applies. The verdict logic on its
own, then the whole check against a small stand-in for the engine whose judge is scripted (no compilers needed)."""

import contextlib
import json
import struct

from decompnet.app.rangecheck import RangeChecks, Step, evaluate

GCC = ("ee-gcc-2.95.3", ["-O2", "-G8"])
CW = ("mwcps2-3.0.1", ["-O3", "-sdatathreshold", "8"])


def steps(*verdicts, start=0x2000, step=0x100):
    return [Step(start + i * step, start + (i + 1) * step, v) for i, v in enumerate(verdicts)]


ORIGIN = Step(0x1000, 0x1100, "origin")


def test_a_second_function_confirms_and_the_range_covers_what_lies_between():
    left = [Step(0x0F00, 0x1000, "neutral"), Step(0x0E00, 0x0F00, "confirmed"), Step(0x0D00, 0x0E00, "refuted")]
    status, start, end, nxt = evaluate(left, ORIGIN, steps("unknown"))
    assert (status, start, end, nxt) == ("confirmed", 0x0E00, 0x1100, None)


def test_refuted_neighbours_on_both_sides_make_it_a_quirk():
    left = [Step(0x0F00, 0x1000, "neutral"), Step(0x0E00, 0x0F00, "refuted")]
    assert evaluate(left, ORIGIN, steps("refuted"))[0] == "quirk"


def test_a_refuted_neighbour_further_out_is_not_a_wall():
    # the nearest testable neighbour on the right is unknown: the check goes on with it
    status, _, _, nxt = evaluate([Step(0x0F00, 0x1000, "refuted")], ORIGIN, steps("unknown", "refuted"))
    assert status == "checking" and nxt.vram == 0x2000


def test_the_nearest_unknown_neighbour_is_next():
    status, start, end, nxt = evaluate([Step(0x0F00, 0x1000, "unknown")], ORIGIN, steps("neutral", "unknown"))
    assert status == "checking" and (start, end) == (0x1000, 0x1100) and nxt.vram == 0x0F00


# ---------------------------------------------------------------------------------------------- the whole check

class FakeNet:
    """What RangeChecks uses of the engine: a project's settings and functions, the judge (scripted: which compilers
    each function's C matches with), priorities, notes and events."""

    project_store = lambda self, project:self.store
    auto_compiler = True

    def __init__(self, functions, matches):
        self.proj = {"id": 1, "slug": "game", "config": json.dumps({
            "compiler": {"toolchain": GCC[0], "flags": GCC[1]}, "compiler_ranges": [], "big_endian": False})}
        self.rows = functions
        self.matches = matches  # name -> set of toolchains its C matches with
        self.uncompilable = set()  # (name, toolchain): its C doesn't compile with that compiler
        self.priority, self.notes, self.events, self.applied = [], [], [], []
        self.sql, self.judged = [], []  # what was read, and what the judge was asked
        self.store = self
        from decompnet.read_cache import ReadCache
        self.read_cache = ReadCache(bypass=lambda: True)  # this scripted store has no revision triggers
        self.read_version = lambda *args: 0
        self.rangechecks = RangeChecks(self)
        self.rangechecks.background = False

    # the store
    def all(self, sql, *args):
        self.sql.append(sql)
        return self.rows

    def one(self, sql, *args):
        self.sql.append(sql)
        return next((r for r in self.rows if r["id"] == args[0]), None)

    def tx(self):
        return contextlib.nullcontext(self)

    def execute(self, sql, args=()):  # (tx's db)
        self.sql.append((sql, args))

    def _event(self, db, pid, agent, kind, detail):
        self.events.append(detail)

    # the engine
    def cfg(self, proj):
        return json.loads(self.proj["config"])

    def _project(self, slug):
        return self.proj

    def _update_cfg(self, slug, change):
        cfg = self.cfg(self.proj)
        change(cfg)
        self.proj["config"] = json.dumps(cfg)
        return cfg

    def _function(self, name, slug):
        return next(r for r in self.rows if r["name"] == name)

    def compiler_map(self, proj):
        return None

    def _source_of(self, fn):
        return fn["name"] if fn["name"] in self.matches else None

    def _judge_with(self, proj, fn, toolchain, flags, source):
        self.judged.append((fn["name"], toolchain))
        if (fn["name"], toolchain) in self.uncompilable:
            return False, None, "error: syntax error before `*'"
        said = self.matches.get(fn["name"], set())  # toolchains, or (toolchain, flags) where the flags matter
        return toolchain in said or (toolchain, tuple(flags)) in said, None, ""

    def _context(self, project_id, unit=""):
        return {"unit": "", "version": 1, "header": ""}

    def set_priority(self, slug, name, on=True):
        self.priority = [n for n in self.priority if n != name] + ([name] if on else [])

    def local_agent(self, name):
        return object(), ""

    def add_note(self, agent, slug, text, function=None):
        self.notes.append((function, text))

    def auto_adjusts(self, proj):
        return self.auto_compiler

    def _short(self, label):
        return label[0]

    def set_compiler_ranges(self, slug, ranges, toolchain, flags):
        self.applied.append((ranges, toolchain))


def functions(n):
    code = struct.pack("<20I", *[0] * 20)  # 20 instructions: long enough to test
    return [{"id": i + 1, "name": f"f{i}", "vram": 0x100000 + i * 0x80, "size": 0x50, "n_insns": 20, "status": "open",
             "matched_source": None, "target": code, "unit": ""} for i in range(n)]


def start(net, origin="f4", label=CW):
    s = {"id": 1}
    net._update_cfg("game", lambda cfg: cfg.setdefault("suggestions", []).append(
        {"id": 1, "status": "open", "ranges": [], "check": None}))
    fn = net._function(origin, "game")
    said = net.rangechecks.propose(net.proj, s, origin, label[0], label[1], [[fn["vram"], fn["vram"] + fn["size"]]])
    return said, net.cfg(net.proj)["range_checks"][-1]


def test_a_neighbour_matching_only_with_the_other_compiler_confirms_and_applies_it():
    net = FakeNet(functions(9), {"f4": {CW[0]}, "f5": {CW[0]}})
    said, check = start(net)
    assert "Range check #1" in said
    assert check["status"] == "confirmed" and check["range"] == [0x100200, 0x1002D0]
    assert net.applied == [([[0x100200, 0x1002D0]], CW[0])]
    assert net.cfg(net.proj)["suggestions"][0]["status"] == "applied"


def test_neighbours_built_by_the_games_compiler_on_both_sides_make_it_a_quirk():
    rows = functions(9)
    for r in rows:
        if r["name"] in ("f3", "f5"):
            r.update(status="matched", matched_source=r["name"])
    net = FakeNet(rows, {"f4": {CW[0]}, "f3": {GCC[0]}, "f5": {GCC[0]}})
    _, check = start(net)
    assert check["status"] == "quirk" and not net.applied
    assert net.cfg(net.proj)["suggestions"][0]["status"] == "dismissed"
    assert any(fn == "f4" and "Look for C that matches with the project's compiler" in t for fn, t in net.notes)


def test_c_that_doesnt_compile_with_the_ranges_compiler_refutes_nothing():
    """A GBA game's C++ methods sit among C functions whose C isn't valid C++: each range agents found for a method,
    matches included, was dismissed as a quirk because its neighbours' C "didn't match" with agbcp, when it didn't
    even compile. That's no evidence either way: the check goes on, and the suggestion isn't dismissed."""
    rows = functions(9)
    for r in rows:
        if r["name"] in ("f3", "f5"):
            r.update(status="matched", matched_source=r["name"])
    net = FakeNet(rows, {"f4": {CW[0]}, "f3": {GCC[0]}, "f5": {GCC[0]}})
    net.uncompilable = {(name, CW[0]) for name in ("f3", "f5")}
    _, check = start(net)
    assert check["status"] in ("checking", "waiting") and not net.applied
    assert net.cfg(net.proj)["suggestions"][0]["status"] == "open"
    assert not any("Look for C that matches with the project's compiler" in t for _, t in net.notes)


def test_check_again_weighs_settled_parts_again():
    """A part judged under an older rule kept its verdict for good: a GBA game's C++ parts stayed "doubtful" after the
    rule that made them so was fixed. Checking again now weighs every applied part from scratch."""
    rows = functions(9)
    for r in rows:
        if r["name"] in ("f3", "f4", "f5"):
            r.update(status="matched", matched_source=r["name"])
    net = FakeNet(rows, {"f4": {CW[0]}, "f3": {GCC[0]}, "f5": {GCC[0]}})
    f4 = net._function("f4", "game")
    part = {"start": f4["vram"], "end": f4["vram"] + f4["size"], "toolchain": CW[0], "flags": CW[1]}
    net._update_cfg("game", lambda cfg: cfg.__setitem__("compiler_ranges", [part]))
    net.rangechecks.audit(net.proj)
    (first,) = net.cfg(net.proj)["range_checks"]
    assert first["status"] == "quirk"  # its neighbours "refute" it
    net.uncompilable = {(name, CW[0]) for name in ("f3", "f5")}  # what the fixed rule sees: their C isn't CW's
    net.rangechecks.audit(net.proj)
    assert net.cfg(net.proj)["range_checks"][0]["status"] == "quirk"  # a plain look keeps a settled verdict
    assert net.rangechecks.reweigh_audits(net.proj) == 1
    (again,) = net.cfg(net.proj)["range_checks"]
    assert again["status"] == "waiting" and again["id"] == first["id"]


def test_c_that_matches_with_both_compilers_is_no_evidence():
    net = FakeNet(functions(9), {"f4": {CW[0], GCC[0]}})
    _, check = start(net)
    assert check["status"] == "quirk" and "matches the game with today's compiler too" in check["said"]


GCC_O1 = (GCC[0], ["-O1", "-G8"])  # the game's compiler with other flags


def test_the_games_compiler_with_other_flags_is_tested_not_taken_for_todays():
    """An N64 game's audio functions matched only with IDO -framepointer, its libultra with -O1: the checks took
    those for the game's own IDO -O2 (one kind of compiler) and dismissed 85 suggestions without a compile."""
    net = FakeNet(functions(9), {"f4": {(GCC_O1[0], tuple(GCC_O1[1]))}, "f5": {(GCC_O1[0], tuple(GCC_O1[1]))}})
    _, check = start(net, label=GCC_O1)
    assert check["status"] == "confirmed" and check["range"] == [0x100200, 0x1002D0]


def test_a_function_too_short_to_tell_leaves_it_to_its_neighbours():
    rows = functions(9)
    rows[4]["n_insns"] = 4  # f4: a few instructions come out the same from either compiler
    net = FakeNet(rows, {"f4": {CW[0], GCC[0]}, "f3": {CW[0]}, "f5": {CW[0]}})
    _, check = start(net)
    assert check["status"] == "confirmed"


def test_checks_dismissed_without_a_compile_are_weighed_again_once():
    net = FakeNet(functions(9), {"f4": {(GCC_O1[0], tuple(GCC_O1[1]))}, "f5": {(GCC_O1[0], tuple(GCC_O1[1]))}})
    origin = 0x100200
    wrong = {"suggestion": 1, "toolchain": GCC_O1[0], "flags": GCC_O1[1], "origin": origin, "origin_source": None,
             "spans": [[origin, origin + 0x50]], "status": "quirk", "evidence": {}, "tasks": [], "given_up": [],
             "range": [origin, origin + 0x50], "said": "a quirk: f4's C matches the game with today's compiler too: it "
             "says nothing about the compiler", "t": 0}
    other = dict(wrong, toolchain=CW[0], flags=CW[1], id=3, suggestion=2)  # another compiler: a verdict that stands
    net._update_cfg("game", lambda cfg: cfg.update(
        suggestions=[{"id": 1, "status": "dismissed", "ranges": [], "check": None},
                     {"id": 2, "status": "dismissed", "ranges": [], "check": None}],
        range_checks=[dict(wrong, id=1), dict(wrong, id=2), other]))
    assert net.rangechecks.reopen("game") == 1  # the second is the same suggestion again: it stays dismissed
    cfg = net.cfg(net.proj)
    assert [c["status"] for c in cfg["range_checks"]] == ["confirmed", "quirk", "quirk"]
    assert [s["status"] for s in cfg["suggestions"]] == ["applied", "dismissed"]
    assert any("DELETE FROM notes" in sql[0] and "Range check #1: %" in sql[1] for sql in net.sql if isinstance(sql, tuple))
    assert net.rangechecks.reopen("game") == 0  # once


def test_without_evidence_the_nearest_neighbour_goes_to_an_agent_and_giving_up_moves_on():
    net = FakeNet(functions(9), {"f4": {CW[0]}})
    _, check = start(net)
    # #260: an agent has to answer, so the check waits; "checking" made the Settings panel say "checking…" forever
    assert check["status"] == "waiting" and net.priority == ["f3"]
    assert any(fn == "f3" and "try_compiler(\"f3\"" in t for fn, t in net.notes)
    # the agent gives up: inconclusive, the next neighbour (the other side) is tried
    net.rangechecks.gave_up(net.proj, net._function("f3", "game"))
    assert net.priority == ["f5"]
    # f5's agent finds C that matches only with CodeWarrior: confirmed
    net.matches["f5"] = {CW[0]}
    net.rangechecks.tried(net.proj, net._function("f5", "game"), CW[0], CW[1], "f5", True)
    check = net.cfg(net.proj)["range_checks"][-1]
    assert check["status"] == "confirmed" and net.priority == []


def test_a_rom_check_waiting_for_an_agent_answers_not_checking(tmp_path):
    """#260: a check whose neighbour went to an agent waits for it; the Settings panel must not say "checking…"
    while no run is weighing it."""
    from decompnet.app.engine import RomNetwork

    from .test_loading import tiny_game

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    proj = tiny_game(net, functions=9)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET n_insns=20")  # long enough to be evidence
    net.rangechecks.background = False
    net._update_cfg("game", lambda cfg: cfg.setdefault("suggestions", []).append(
        {"id": 1, "status": "open", "ranges": [], "check": None}))
    origin = net._function("func_4", "game")
    net.rangechecks.propose(proj, {"id": 1}, "func_4", CW[0], CW[1],
                            [[origin["vram"], origin["vram"] + origin["size"]]])
    (check,) = net.cfg(net.project_row("game"))["range_checks"]
    assert check["status"] == "waiting"
    assert net.compiler_answer("game")["checking"] is False


def test_a_rom_check_left_checking_does_not_spin_after_a_restart(tmp_path):
    """#260: an older version saved the check as "checking" and nothing was running after a restart. A fresh network
    over the same database answers that it isn't checking, and saves the check as waiting with a reason."""
    from decompnet.app.engine import RomNetwork

    from .test_loading import tiny_game

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    tiny_game(net)
    stale = {"id": 1, "suggestion": None, "toolchain": CW[0], "flags": CW[1], "origin": 0x100000,
             "origin_source": None, "spans": [[0x100000, 0x100010]], "status": "checking", "evidence": {},
             "tasks": [], "given_up": [], "range": None, "t": 0}
    net._update_cfg("game", lambda cfg: cfg.__setitem__("range_checks", [stale]))
    restarted = RomNetwork(tmp_path / "app.db", tmp_path)
    assert restarted.compiler_answer("game")["checking"] is False
    (check,) = restarted.cfg(restarted.project_row("game"))["range_checks"]
    assert check["status"] == "waiting" and "restarted" in check["said"]


def test_a_rom_check_whose_run_cannot_start_undoes_its_working_mark(monkeypatch):
    """#260 review: threading.Thread.start() can fail ("can't start new thread"); _drain then never runs its
    finally, so working() stayed true and the panel said "checking…" forever."""
    import threading

    net = FakeNet(functions(9), {})
    check = {"id": 1, "suggestion": None, "toolchain": CW[0], "flags": CW[1], "origin": 0x100000,
             "origin_source": None, "spans": [[0x100000, 0x100010]], "status": "checking", "evidence": {},
             "tasks": [], "given_up": [], "range": None, "t": 0}
    net._update_cfg("game", lambda cfg: cfg.__setitem__("range_checks", [check]))
    net.rangechecks.background = True

    def cannot_start(_thread):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(threading.Thread, "start", cannot_start)
    net.rangechecks.recheck("game", 1)
    assert net.rangechecks.working("game") is False
    (check,) = net.cfg(net.proj)["range_checks"]
    assert check["status"] == "waiting" and "could not start" in check["said"] and "next match" in check["said"]


def test_a_rom_check_whose_range_no_longer_holds_a_function_waits_with_a_reason():
    """#260: the early way out of a weigh used to leave the check as "checking" with no work behind it."""
    net = FakeNet(functions(9), {})
    check = {"id": 1, "suggestion": None, "toolchain": CW[0], "flags": CW[1], "origin": 0x999999,
             "origin_source": None, "spans": [[0x999999, 0x999A00]], "status": "checking", "evidence": {},
             "tasks": [], "given_up": [], "range": None, "t": 0}
    net._update_cfg("game", lambda cfg: cfg.__setitem__("range_checks", [check]))
    net.rangechecks.recheck("game", background=False)
    (check,) = net.cfg(net.proj)["range_checks"]
    assert check["status"] == "waiting" and "no longer holds" in check["said"]


def test_a_rom_check_that_fails_to_weigh_waits_with_a_reason(monkeypatch):
    """#260: an exception in a weigh was logged and the check stayed "checking" forever."""
    net = FakeNet(functions(9), {"f4": {CW[0]}})
    start(net)

    def fail(*args):
        raise RuntimeError("boom")
    monkeypatch.setattr(net.rangechecks, "_weigh", fail)
    net.rangechecks.recheck("game", background=False)
    check = net.cfg(net.proj)["range_checks"][-1]
    assert check["status"] == "waiting" and check["said"].startswith("waiting: weighing it failed")
    assert "next match" in check["said"]  # true in ROM mode: a match rechecks the open checks (autopilot.on_match)


def test_a_rom_check_that_fails_keeps_evidence_an_agent_added_while_it_ran(monkeypatch):
    """#260 review: a run that fails used to save its early copy of the check over evidence try_compiler added while
    the run was waiting. Only the stored check's status and reason change now."""
    net = FakeNet(functions(9), {"f4": {CW[0]}})
    start(net)

    def fail_after_a_try(proj, c, *args):
        with monkeypatch.context() as patch:
            patch.setattr(net.rangechecks, "recheck", lambda *a, **k: None)  # (would wait on this run's own lock)
            net.rangechecks.tried(proj, net._function("f5", "game"), CW[0], CW[1], "f5", True)
        raise RuntimeError("boom")
    monkeypatch.setattr(net.rangechecks, "_weigh", fail_after_a_try)
    net.rangechecks.recheck("game", background=False)
    check = net.cfg(net.proj)["range_checks"][-1]
    assert check["evidence"][str(net._function("f5", "game")["vram"])] == "confirmed"
    assert check["status"] == "waiting" and check["said"].startswith("waiting: weighing it failed")


def test_a_new_rom_check_is_not_said_to_have_restarted_before_its_recheck(monkeypatch):
    """#260 review: propose() saves a check as "checking" a moment before recheck() marks the project working. A
    normalise() between the two must not call the brand-new check a restart."""
    net = FakeNet(functions(9), {"f4": {CW[0]}})
    monkeypatch.setattr(net.rangechecks, "recheck", lambda *a, **k: None)  # (the panel asks before the recheck starts)
    start(net)
    check = net.cfg(net.proj)["range_checks"][-1]
    assert check["status"] == "checking"
    assert net.rangechecks.normalise("game") == 0
    check = net.cfg(net.proj)["range_checks"][-1]
    assert check["status"] == "checking" and "restarted" not in check.get("said", "")


def test_a_recheck_reads_the_functions_once_and_never_their_assembly():
    """GTA San Andreas: each of its 62 open checks read every column of every function (73 MB of assembly), 17 s
    after every match. A run reads the functions' addresses once, and the judge's columns for the few it judges."""
    net = FakeNet(functions(9), {"f4": {CW[0]}})
    start(net)
    for origin in ("f1", "f7"):  # three open checks
        fn = net._function(origin, "game")
        net.rangechecks.propose(net.proj, {"id": 1}, origin, CW[0], CW[1], [[fn["vram"], fn["vram"] + fn["size"]]])
    net.sql.clear()
    net.rangechecks.recheck("game", background=False)
    assert sum(sql.lstrip().startswith("SELECT id, name, vram") for sql in net.sql) == 1
    assert not any("*" in sql or "asm" in sql for sql in net.sql)


def test_the_same_c_is_judged_once():
    net = FakeNet(functions(9), {"f4": {CW[0]}})
    start(net)
    asked = len(net.judged)
    net.rangechecks.recheck("game", background=False)  # nothing changed: the verdicts are remembered
    assert asked and len(net.judged) == asked


def test_a_check_with_nothing_new_is_not_written_again():
    """GTA San Andreas: its 60 unsettled audits wrote the game's 193 KB of settings again on every recheck."""
    net = FakeNet(functions(9), {})
    fn = net._function("f4", "game")
    net._update_cfg("game", lambda cfg: cfg.__setitem__("compiler_ranges", [
        {"start": fn["vram"], "end": fn["vram"] + fn["size"], "toolchain": CW[0], "flags": CW[1]}]))
    assert net.rangechecks.audit(net.proj) == 1
    writes, real = [], net._update_cfg
    net._update_cfg = lambda slug, change: writes.append(1) or real(slug, change)
    net.rangechecks.recheck("game", background=False)
    assert net.cfg(net.proj)["range_checks"][0]["status"] == "waiting" and not writes


def test_a_burst_of_rechecks_is_one_run(monkeypatch):
    """Matches come faster than a recheck runs: each one started its own run (92 queued at once on GTA San Andreas).
    Requests made close together wait for each other and run once."""
    import threading
    import time

    from decompnet.app import rangecheck

    monkeypatch.setattr(rangecheck, "RECHECK_DEBOUNCE_SECONDS", 0.05)
    net = FakeNet(functions(9), {"f4": {CW[0]}})
    start(net)
    net.rangechecks.background = True
    runs, done = [], threading.Event()
    real = net.rangechecks._run

    def run(slug, wanted):
        runs.append(set(wanted))
        real(slug, wanted)
        done.set()
    net.rangechecks._run = run
    for _ in range(20):
        net.rangechecks.recheck("game")
    net.rangechecks.recheck("game", 1)
    assert done.wait(5)
    time.sleep(0.2)
    assert runs == [{None, 1}]


def test_auto_adjust_is_a_setting_of_each_project(tmp_path):
    """Ridge Racer V's agents kept finding quirks while GTA San Andreas's ranges were real: one game wants proven
    suggestions to apply by themselves, another not. A project without its own setting keeps the app's older one."""
    from decompnet.app.engine import RomNetwork

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        for slug in ("rr5", "gta"):
            db.execute("INSERT INTO projects(slug, name, root, config) VALUES(?,?,?,?)",
                       (slug, slug, str(tmp_path), json.dumps({"kind": "rom", "compiler": {"toolchain": GCC[0], "flags": GCC[1]}})))
    net.auto_compiler = True  # the app's older, global setting
    assert net.auto_adjusts(net._project("rr5")) and net.auto_adjusts(net._project("gta"))
    net.set_auto_adjust("rr5", False)
    assert not net.auto_adjusts(net._project("rr5")) and net.auto_adjusts(net._project("gta"))


def test_waiting_explains_short_matches_without_discrediting_them():
    claim = {"spans": [[0x1000, 0x1040]]}
    rows = [{"vram": 0x1000, "status": "matched", "n_insns": 8},
            {"vram": 0x1020, "status": "matched", "n_insns": 8}]
    said = RangeChecks.waiting_reason(claim, rows)
    assert "minimum 12" in said and "adjoining short matches" in said and "matches remain valid" in said
    rows[0]["n_insns"] = rows[1]["n_insns"] = 20
    assert "too short" not in RangeChecks.waiting_reason(claim, rows)


def test_switch_tables_read_the_assembly_a_range_checks_row_leaves_out():
    from types import SimpleNamespace

    from decompnet.app import switch_tables
    read = []
    store = SimpleNamespace(one=lambda sql, id: read.append(id) or {"asm": "", "id": id})
    net = SimpleNamespace(is_rom=lambda p: True, project_store=lambda id: store)
    assert switch_tables._read(net, {"arch": "mips", "id": 1}, {"id": 7}) == [] and read == [7]
