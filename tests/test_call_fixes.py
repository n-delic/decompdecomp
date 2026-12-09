"""Functions their callers disagree with, rewritten the way they're called (port/call_fixes.py), on
test_port_readiness' homemade project; the console judge is stood in for."""
import json

import pytest

from decompnet.network import NetworkError
from decompnet.port import call_fixes, pc_compile
from decompnet.port.wasm import build as wasm_build
from decompnet.port.wasm import calls as wasm_calls
from decompnet.port.wasm import play
from tests.test_port_readiness import project  # noqa: F401  (the fixture)


def test_a_void_draft_returns_its_trailing_call_as_callers_expect():
    src = "M2C_UNK act();\n\nvoid isFire(void *arg0) {\n    act(arg0, 8);\n}\n"
    out = call_fixes.rewrite(src, "isFire", ("s32", ["Ctl *pThis"]), passed=None, takes_result=True, whole=True)
    assert "s32 isFire(Ctl *arg0) {\n    return act(arg0, 8);" in out
    # no trailing call: nothing says what $v0 holds, so no rewrite
    assert call_fixes.rewrite("void f(s32 a) {\n    x = a;\n}\n", "f", None, passed=None, takes_result=True,
                              whole=False) is None


def test_arguments_callers_pass_are_declared_and_unused_ones_they_leave_out_go():
    more = call_fixes.rewrite("void ev(s32 arg0, Vec arg1) {\n    foo(arg0);\n}\n", "ev", None, passed=(3, 3),
                              takes_result=False, whole=False)
    assert more.startswith("void ev(s32 arg0, Vec arg1, s32 arg2) {")
    fewer = call_fixes.rewrite("void e(s32 arg0, s32 arg1, s32 arg2) {\n    foo(arg0, arg1);\n}\n", "e", None,
                               passed=(2, 2), takes_result=False, whole=False)
    assert fewer.startswith("void e(s32 arg0, s32 arg1) {")
    # an argument it reads that a caller leaves out stays: only the console's leftover register gives it
    assert call_fixes.rewrite("void e(s32 arg0, s32 arg1) {\n    foo(arg1);\n}\n", "e", None, passed=(1, 1),
                              takes_result=False, whole=False) is None


def test_prototypes_are_read_from_declarations():
    assert call_fixes.prototype("extern float isFire (Ctl *pThis);", "isFire") == ("float", ["Ctl *pThis"])
    assert call_fixes.prototype("s32 *f(s32, void *);", "f") == ("s32 *", ["s32", "void *"])
    assert call_fixes.prototype("s32 f();", "f") == ("s32", None)
    assert call_fixes.prototype("    x = f(1);", "f") is None


def test_each_rewrite_is_judged_and_only_matches_are_kept(project, monkeypatch, tmp_path):  # noqa: F811
    net, _ = project
    monkeypatch.setattr(play, "game", lambda net, slug: (tmp_path, {}, None))
    with pytest.raises(NetworkError, match="Build the game for the browser first"):
        call_fixes.fix(net, "game", print)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET matched_source=? WHERE name='update'",
                   ("s32 helper(char *s);\nvoid update(void) { if (helper(0)) draw_hud(1); }",))
        db.execute("UPDATE functions SET matched_source=? WHERE name='helper'",
                   ("void helper(void *arg0) {\n    draw_hud(arg0);\n}",))
        db.execute("UPDATE functions SET status='matched', matched_source=? WHERE name='draw_hud'",
                   ("void draw_hud(void) {\n}",))
    build = tmp_path / "port" / "wasm" / "build"
    build.mkdir(parents=True)
    (build / "calls.json").write_text(json.dumps({"update": [
        {"callee": "helper", "caller": "update", "kind": "void-result"},
        {"callee": "draw_hud", "caller": "update", "kind": "extra-arguments", "passed": 1, "declared": 0}]}))
    judged = []

    def console(proj, header, sources=None, only=None, header_for=None, progress=None):
        judged.extend(sorted(f["name"] for f in only))
        # as if its bytes moved, unless the console is given its old C behind #else
        return [(f["name"], "compiles but no longer matches") for f in only
                if f["name"] == "draw_hud" and "#else" not in sources[f["id"]]]
    monkeypatch.setattr(net, "regression_test", console)
    monkeypatch.setattr(pc_compile, "compiler", lambda log=print: ["cc"])
    monkeypatch.setattr(pc_compile, "compile_one", lambda header, source, **kw: [])
    synced, rebuilt = [], []
    monkeypatch.setattr(net.progress, "sync", lambda slug, **kw: synced.append((slug, kw.get("force"))))
    monkeypatch.setattr(play, "inputs", lambda net, slug, log=print: {})

    def fake_build(repo, **kw):
        rebuilt.append(repo)
        # Simulate the rebuilt calls.json where both rewritten functions now agree.
        (repo / "port" / "wasm" / "build" / "calls.json").write_text(json.dumps({}))
        return repo / "port" / "wasm" / "build" / "game"

    monkeypatch.setattr(wasm_build, "build", fake_build)
    lines = []
    result = call_fixes.fix(net, "game", lines.append)
    assert synced == [("game", True)]
    assert rebuilt == [tmp_path]
    assert judged[:2] == ["draw_hud", "helper"]  # the callees, not their callers
    assert result["kept"] == ["draw_hud", "helper"] and result["behind_port"] == ["draw_hud"] and result["calls"] == 2
    assert net._function("helper", "game")["matched_source"] == \
        "s32 helper(char *arg0) {\n    return draw_hud(arg0);\n}"
    # the console's compiler can't take the rewrite, so it's behind #ifdef PORT with the old C in the #else
    assert net._function("draw_hud", "game")["matched_source"] == call_fixes.behind_port(
        "void draw_hud(void) {\n}", "void draw_hud(s32 arg0) {\n}")
    assert result["refused"] == []
    assert result["rebuilt"] is True
    assert result["before_calls"] == 2 and result["after_calls"] == 0 and result["agreed_calls"] == 2
    assert "All 2 additional calls now agree" in result["summary"]
    assert not any("Build again" in line for line in lines)
    assert wasm_calls.load_refused(build) == {}


def test_partial_rebuild_and_no_rewrite_summaries(project, monkeypatch, tmp_path):  # noqa: F811
    net, _ = project
    monkeypatch.setattr(play, "game", lambda net, slug: (tmp_path, {}, None))
    with net.store.tx() as db:
        db.execute("UPDATE functions SET matched_source=? WHERE name='update'",
                   ("s32 helper(char *s);\nvoid update(void) { if (helper(0)) draw_hud(1); }",))
        db.execute("UPDATE functions SET matched_source=? WHERE name='helper'",
                   ("void helper(void *arg0) {\n    draw_hud(arg0);\n}",))
        # draw_hud has no trailing call and takes no result; cannot be rewritten for void-result
        db.execute("UPDATE functions SET status='matched', matched_source=? WHERE name='draw_hud'",
                   ("void draw_hud(s32 a) {\n    s32 x = a;\n}",))
    build = tmp_path / "port" / "wasm" / "build"
    build.mkdir(parents=True)
    calls_path = build / "calls.json"
    calls_path.write_text(json.dumps({"update": [
        {"callee": "helper", "caller": "update", "kind": "void-result"},
        {"callee": "draw_hud", "caller": "update", "kind": "void-result"}]}))
    monkeypatch.setattr(net, "regression_test", lambda *a, **kw: [])
    monkeypatch.setattr(net.progress, "sync", lambda *a, **kw: True)
    monkeypatch.setattr(play, "inputs", lambda *a, **kw: {})
    rebuilt = []

    def fake_build(repo, **kw):
        rebuilt.append(repo)
        # Only helper was rewritten, so 1 of 2 calls remains.
        calls_path.write_text(json.dumps({"update": [
            {"callee": "draw_hud", "caller": "update", "kind": "void-result"}]}))
        return build / "game"

    monkeypatch.setattr(wasm_build, "build", fake_build)
    lines = []
    result = call_fixes.fix(net, "game", lines.append)
    assert rebuilt == [tmp_path]
    assert result["agreed_calls"] == 1 and result["before_calls"] == 2 and result["after_calls"] == 1
    assert "1 additional call now agrees (2 → 1 left in 1 function; 1 function rewritten)." == result["summary"]
    # Refused details stay in calls_refused.json for the drawer, not dumped as a wall of text in the log.
    assert not any("draw_hud (" in line for line in lines)
    assert "draw_hud" in wasm_calls.load_refused(build)

    # Second run: nothing left can be rewritten, so no rebuild is triggered.
    rebuilt.clear()
    lines.clear()
    second = call_fixes.fix(net, "game", lines.append)
    assert rebuilt == []
    assert second["rebuilt"] is False and second["agreed_calls"] == 0
    assert second["summary"].startswith("0 additional calls agree")
    assert not any("Build again" in line for line in lines)


def test_callers_types_are_read_as_the_callees_file_names_them():
    text = "typedef struct Thing Thing;\nstruct Known { int x; };\n"
    assert call_fixes.local_type("M2C_UNK", text) == "s32"
    assert call_fixes.local_type("M2C_UNK16 *", text) == "s16 *"
    assert call_fixes.local_type("Thing *", text) == "Thing *"
    assert call_fixes.local_type("CGameObjectInstance *", text) == "void *"
    assert call_fixes.local_type("BOOL", text) is None
    assert call_fixes.local_type("unsigned char", text) == "unsigned char"
    view = call_fixes._local_view(("M2C_UNK", ["CGameObjectInstance *pThis", "BOOL on"]), text)
    assert view == ("s32", None)
    assert call_fixes._local_view(("float", ["Other *p"]), text) == ("float", ["void *p"])


def test_a_result_falls_back_to_the_trailing_calls_own_type():
    src = "s32 g(void *a);\nvoid f(void *a) {\n    g(a);\n}\n"
    assert call_fixes._trailing_type(src, "f", src) == "s32"
    assert call_fixes._trailing_type("void f(void) {\n    h();\n}\n", "f", "") == "s32"
    assert call_fixes._trailing_type("u8 h(void);\nvoid f(void) {\n    h();\n}\n", "f",
                                     "u8 h(void);\n") == "u8"


def test_same_line_comment_nameless_m2c_and_targeted_type_rewrites():
    # Leading /* doc comment */ on the same line as the function signature (common after polishing).
    commented = "/* Checks overlap. */ s32 aabbOverlaps(void *boxA, void *boxB) {\n    return boxA == boxB;\n}\n"
    out = call_fixes.rewrite(commented, "aabbOverlaps", ("u8", ["void *", "void *"]),
                             passed=None, takes_result=False, whole=False, result_type="i8")
    assert out.startswith("/* Checks overlap. */ u8 aabbOverlaps(void *boxA, void *boxB) {")

    # Nameless M2C_UNK parameters in caller prototypes must stay typed (`s32 group`, not bare `group`).
    view = call_fixes._local_view(("M2C_UNK", ["u16", "M2C_UNK", "M2C_UNK"]), "")
    assert view == ("s32", ["u16", "s32", "s32"])
    cue = "/* Cue. */ void playSfxTableCue(s32 bank, s32 group, s32 slot) {\n    start(bank, group, slot);\n}\n"
    out = call_fixes.rewrite(cue, "playSfxTableCue", view, passed=None, takes_result=False, whole=True)
    assert "void playSfxTableCue(u16 bank, s32 group, s32 slot) {" in out

    # Typed struct pointers stay intact (never downgraded to `void *`) while result_type fixes `s32` -> `u8`.
    mesh = "s32 segmentHitsMesh(Vec3f *verts, Poly *polys) {\n    return verts->x > 0;\n}\n"
    mesh_view = call_fixes._local_view(("u8", ["OtherVec *", "OtherPoly *"]), "typedef struct { f32 x; } Vec3f;")
    out_whole = call_fixes.rewrite(mesh, "segmentHitsMesh", mesh_view, passed=None, takes_result=False, whole=True)
    assert "u8 segmentHitsMesh(Vec3f *verts, Poly *polys) {" in out_whole
    out_targeted = call_fixes.rewrite(mesh, "segmentHitsMesh", ("u8", None), passed=None, takes_result=False,
                                      whole=False, result_type="i8")
    assert "u8 segmentHitsMesh(Vec3f *verts, Poly *polys) {" in out_targeted

    # Function pointer parameters stay intact while arg_types fixes only the disagreeing scalar parameter.
    cb = "void applyToObjectsById(s32 objectId, M2C_UNK (*callback)(void *)) {\n    callback(0);\n}\n"
    out_cb = call_fixes.rewrite(cb, "applyToObjectsById", None, passed=None, takes_result=False,
                                whole=False, arg_types={0: ("i16", True)})
    assert "void applyToObjectsById(u16 objectId, M2C_UNK (*callback)(void *)) {" in out_cb

    # Float parameters and return types are never swapped with integers (whole=True or targeted), because changing
    # `f32 x` to `s32 x` without rewriting the body inserts silent int-to-float conversions on raw float bit patterns.
    look = "void guLookAtF(float mf[4][4], float xEye) {\n    mf[0][0] = xEye;\n}\n"
    assert call_fixes.rewrite(look, "guLookAtF", None, passed=None, takes_result=False,
                              whole=False, arg_types={1: ("i32", False)}) is None
    tr = "void grTranslateF(void *mtx, f32 x, f32 y, f32 z) {\n    ((f32 *)mtx)[12] = x;\n}\n"
    assert call_fixes.rewrite(tr, "grTranslateF", ("void", ["void *", "s32", "s32", "s32"]),
                              passed=None, takes_result=False, whole=True) is None
    ret_f = "f32 getX(void) {\n    return 1.5f;\n}\n"
    assert call_fixes.rewrite(ret_f, "getX", ("s32", []), passed=None, takes_result=False, whole=True) is None
    assert call_fixes.rewrite(ret_f, "getX", ("s32", None), passed=None, takes_result=False,
                              whole=False, result_type="i32") is None

    # plan() records argument-type and result-type mismatches from calls.json.
    p = call_fixes.plan({"caller": [
        {"callee": "applyToObjectsById", "caller": "caller", "kind": "argument-type",
         "argument": 1, "passed": "i16", "declared": "i32", "unsigned": True},
        {"callee": "aabbOverlaps", "caller": "caller", "kind": "result-type",
         "passed": "i8", "declared": "i32"},
    ]})
    assert p["applyToObjectsById"]["arg_types"][0][("i16", True)] == 1
    assert p["aabbOverlaps"]["result_types"]["i8"] == 1
