"""The local engine on Demo Quest 64: import, claim, split, match, rename, read data, export."""

import shutil
from pathlib import Path

import pytest

from decompnet import toolchains
from decompnet.app.engine import RomNetwork
from decompnet.network import NetworkError

from .test_rom import built  # noqa: F401  (fixture that builds the demo ROM)

pytestmark = pytest.mark.skipif(toolchains.installed("gcc-2.7.2-kmc") is None or not shutil.which("ld.lld") or not shutil.which("llvm-objcopy"),
                                reason="needs gcc-2.7.2-kmc, ld.lld and llvm-objcopy to build the demo ROM")

CLAMP = """s32 func_800007D0(s32 v, s32 lo, s32 hi) {
    if (v < lo) {
        return lo;
    }
    if (v > hi) {
        return hi;
    }
    return v;
}"""

DAMAGE = """typedef struct {
    u8 ent[0x1C];
    s32 hp;
    s16 invuln_timer;
    s16 state;
    s32 combo;
} Player;
extern Player D_8004AE34;

void func_80000808(s32 amount) {
    if (D_8004AE34.invuln_timer > 0) {
        return;
    }
    D_8004AE34.hp -= amount;
    if (D_8004AE34.hp <= 0) {
        D_8004AE34.hp = 0;
        D_8004AE34.state = 3;
    }
    D_8004AE34.invuln_timer = 60;
}"""


@pytest.fixture(scope="module")
def net(built, tmp_path_factory):  # noqa: F811
    ws = tmp_path_factory.mktemp("ws")
    net = RomNetwork(ws / "decomp.db", ws)
    slug = net.import_rom(built, confirmed=True, log=lambda *_: None)
    assert slug == "demo-quest-64"
    return net


def test_import_needs_the_ownership_confirmation(built, tmp_path):  # noqa: F811
    with pytest.raises(NetworkError, match="legally obtained"):
        RomNetwork(tmp_path / "d.db", tmp_path).import_rom(built, log=lambda *_: None)


def test_import_is_idempotent_and_described(net, built):  # noqa: F811
    assert net.import_rom(built, confirmed=True, log=lambda *_: None) == "demo-quest-64"
    ov = net.overview("demo-quest-64")
    assert ov["functions"] >= 95 and ov["matched"] == 0 and ov["compiler"]["toolchain"] == "gcc-2.7.2-kmc"
    assert ov["rom"]["game_code"] == "NDQE"


def test_split_match_and_rename(net):
    agent, _ = net.local_agent("tester")
    # exit() never returns, so the disassembler ran it into clamp_s32: split them, then match clamp_s32
    assert "split" in net.split_function(agent, "demo-quest-64", "func_800007C4", "0x800007D0")
    brief = net.claim(agent, "demo-quest-64", "func_800007D0")
    assert "0x800007D0" in brief and "slt " in brief and "m2c" in brief
    out = net.compile_and_diff(agent, "func_800007D0", CLAMP, "demo-quest-64")
    assert out.startswith("✅ MATCH"), out
    out = net.rename_symbol(agent, "demo-quest-64", "func_800007D0", "clamp_s32")
    assert out.startswith("✅"), out
    assert net._function("clamp_s32", "demo-quest-64")["status"] == "matched"
    assert "clamp_s32" in net._function("clamp_s32", "demo-quest-64")["matched_source"]


def test_rename_keeps_a_waiting_compiler_bundle_current(built, tmp_path):  # noqa: F811
    from decompnet.app.function_profile_suggestions import actionable

    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    slug = net.import_rom(built, confirmed=True, log=lambda *_: None)
    old = "func_800081A0"
    agent, _ = net.local_agent("tester")
    fn = net._function(old, slug)
    bundle = {"function": old, "vram": fn["vram"], "size": fn["size"],
              "source": f'const char *{old}(void) {{ return "{old}"; }}',
              "header": f"const char *{old}(void);"}
    net._update_cfg(slug, lambda cfg: cfg.update(suggestions=[
        {"id": 1, "status": "open", "toolchain": "gcc-2.7.2-kmc", "function_match": bundle},
    ]))

    assert net.rename_symbol(agent, slug, old, "renamed_function").startswith("✅")
    proj = net.project_row(slug)
    suggestion, = net.cfg(proj)["suggestions"]
    assert actionable(net, proj, suggestion)
    assert suggestion["function_match"] == dict(
        bundle, function="renamed_function",
        source=f'const char *renamed_function(void) {{ return "{old}"; }}',
        header="const char *renamed_function(void);")


def test_an_address_name_already_given_a_name_is_not_renamed_again(net):
    """Two helpers renamed one function at once: the second rename of its address name added a second name at the
    address and renamed the function, while its matched C kept the first name, so it stopped matching."""
    agent, _ = net.local_agent("tester4")
    assert net.rename_symbol(agent, "demo-quest-64", "func_800081A0", "first_name").startswith("✅")
    with pytest.raises(NetworkError, match="is called `first_name` now"):
        net.rename_symbol(agent, "demo-quest-64", "func_800081A0", "second_name")
    assert net.rename_symbol(agent, "demo-quest-64", "first_name", "second_name").startswith("✅")
    assert net._function("second_name", "demo-quest-64")["vram"] == 0x800081A0


def test_an_address_inside_a_data_block_can_be_named(net):
    """A reimport sized a 70 KB bss block over 76 addresses agents had named; naming one of them again was refused
    as if the block's name were already its own."""
    agent, _ = net.local_agent("tester5")
    syms = net.symbols(net._project("demo-quest-64")["id"])
    block = next(s for s in syms.by_name.values() if s.kind != "func" and s.size >= 8
                 and not any(s.address < a < s.address + s.size for a in syms.by_addr))
    inside = block.address + 4
    assert syms.name_at(inside) == (block.name, 4)
    out = net.rename_symbol(agent, "demo-quest-64", f"D_{inside:08X}", "inner_field")
    assert out.startswith("\u2705"), out
    after = net.symbols(net._project("demo-quest-64")["id"])
    assert after.resolve("inner_field") == inside and after.resolve(block.name) == block.address
    with pytest.raises(NetworkError, match="is called `inner_field` now"):
        net.rename_symbol(agent, "demo-quest-64", f"D_{inside:08X}", "other_name")


def test_an_address_inside_a_function_is_named_as_data(net):
    """An overlay's datum at an address inside another overlay's function got that function's kind when named."""
    agent, _ = net.local_agent("tester6")
    syms = net.symbols(net._project("demo-quest-64")["id"])
    fn = next(s for s in syms.by_name.values() if s.kind == "func" and s.size >= 16
              and not any(s.address < a < s.address + s.size for a in syms.by_addr))
    inside = fn.address + 8
    out = net.rename_symbol(agent, "demo-quest-64", f"D_{inside:08X}", "inner_datum")
    assert out.startswith("\u2705"), out
    after = net.symbols(net._project("demo-quest-64")["id"])
    assert after.by_name["inner_datum"].kind == "data" and after.resolve(fn.name) == fn.address


def test_struct_access_through_an_automatic_name(net):
    agent, _ = net.local_agent("tester2")
    brief = net.get_function("func_80000808", "demo-quest-64")
    assert "D_8004AE50" in brief  # g_player.hp, as the assembly names it
    out = net.compile_and_diff(agent, "func_80000808", DAMAGE, "demo-quest-64")
    assert out.startswith("✅ MATCH"), out
    # renaming the struct's address keeps the match (the source is updated with it)
    assert net.rename_symbol(agent, "demo-quest-64", "D_8004AE34", "g_player").startswith("✅")
    assert "g_player.hp" in net._function("func_80000808", "demo-quest-64")["matched_source"]


def test_wrong_code_gets_a_diff_and_link_notes(net):
    agent, _ = net.local_agent("tester3")
    out = net.compile_and_diff(agent, "func_80000A0C", "void func_80000A0C(s32 p) { mystery(p); }", "demo-quest-64")
    assert "score" in out and "mystery" in out
    # the GUI's diff: the same judge, row by row, with the link problems
    d = net.function_diff("demo-quest-64", "func_80000A0C")
    assert "Mismatch categories (advisory)" in d["mismatch_summary"]
    assert "source_map" in d and isinstance(d["source_map"]["lines"], list)
    assert "C-line mapping" in out or "Compiled C lines associated with differences" in out
    assert d["kind"] == "latest" and d["score"] > 0 and any(r[0] != " " for r in d["rows"])
    assert any("mystery" in p for p in d["problems"])
    assert net.function_diff("demo-quest-64", "func_80000A0C") == d  # cached
    net.compile_and_diff(agent, "func_80000A0C", "void func_80000A0C(s32 p) { p = }", "demo-quest-64")
    broken = net.function_diff("demo-quest-64", "func_80000A0C")
    assert broken["rows"] is None and broken["error"]
    assert net.function_diff("demo-quest-64", "func_80000A0C", "best")["score"] == d["score"]
    assert net.function_diff("demo-quest-64", "func_80000B3C")["rows"] is None  # nothing tried yet
    net.release(agent, "func_80000A0C", "not this", "demo-quest-64")


def test_read_data_and_lists(net):
    text = net.read_data("demo-quest-64", "0x800082C0", 16)
    assert "DEMOQUEST-SAVE" in text
    assert "bss" in net.read_data("demo-quest-64", "g_player", 16)
    assert "clamp_s32" in net.list_functions("demo-quest-64", "matched")


def test_export_and_live(net):
    out = net.export_rom("demo-quest-64", log=lambda *_: None)
    assert out["identical"], out["log"]
    assert "clamp_s32" in (Path(out["path"]) / "src" / "main" / "clamp_s32.c").read_text()
    live = net.live("demo-quest-64")
    assert live["overview"]["matched"] >= 2 and any(e["kind"] == "match" for e in live["events"])
    fmap = net.function_map("demo-quest-64")
    assert sum(f["status"] == "matched" for f in fmap) >= 2
    detail = net.function_detail("demo-quest-64", "clamp_s32")
    assert detail["status"] == "matched" and detail["scores"]
    d = net.function_diff("demo-quest-64", "clamp_s32")
    assert d["kind"] == "matched" and d["score"] == 0 and all(r[0] == " " for r in d["rows"])
    assert any(f["matched_at"] for f in fmap) and all("unit" in f for f in fmap)
    assert net.overview("demo-quest-64")["last_activity"]


def test_find_similar_on_the_rom(net):
    import time

    t = time.time()
    names = [r["name"] for r in net.store.all("SELECT name FROM functions WHERE n_insns > 12 LIMIT 40")]
    outs = [net.find_similar("demo-quest-64", n) for n in names]
    assert time.time() - t < 20
    assert all(o.startswith(("Functions that look like", "No look-alikes")) for o in outs)


def test_autopilot_matches_machine_drafts_for_free(net):
    import time

    before = net.overview("demo-quest-64")["matched"]
    net.start_autopilot("demo-quest-64",foreground=True)
    # Initial drafts now include bounded compiler recovery; keep checking full completion.
    for _ in range(1800):
        if net.autopilot_status("demo-quest-64")["state"] != "running":
            break
        time.sleep(0.1)
    st = net.autopilot_status("demo-quest-64")
    assert st["state"] == "done" and st["tried"] == st["total"] and st["matched"] > 0
    ov = net.overview("demo-quest-64")
    assert ov["matched"] == before + st["matched"] and ov["autopilot"]["matched"] == st["matched"]
    by = net.store.one("SELECT COUNT(*) AS n FROM functions f JOIN agents a ON a.id=f.matched_agent_id "
                       "WHERE a.name='autopilot'")["n"]
    assert by == st["matched"]
    assert not net.store.one("SELECT 1 FROM claims c JOIN agents a ON a.id=c.agent_id WHERE a.name='autopilot'")


def test_steering_priority_instructions_spend(net):
    slug = "demo-quest-64"
    open_fn = net.store.one("SELECT name FROM functions WHERE status='open' ORDER BY n_insns DESC LIMIT 1")["name"]
    assert net.set_priority(slug, open_fn) == [open_fn]
    agent, _ = net.local_agent("steered")
    assert open_fn in net.claim(agent, slug)  # the user's pick comes first, whatever the strategy
    net.release(agent, open_fn, "testing priorities", slug)
    net.set_priority(slug, open_fn, on=False)
    net.set_instructions(slug, "Focus on the game's own code first.")
    from decompnet.app import tools
    assert "Focus on the game's own code first." in tools.project_info(net, slug)
    net.set_claim_order(slug, "untried")
    assert net.overview(slug)["claim_order"] == "untried"
    assert "nobody has tried yet" in tools.project_info(net, slug)
    net.set_claim_order(slug, "")
    net.add_spend(slug, 0.25, 0)
    net.add_spend(slug, 0.5, 1200)
    sp = net.overview(slug)["spend"]
    assert round(sp["usd"], 2) == 0.75 and sp["tokens"] == 1200


def test_stats_say_who_matched_what_and_how_fast(net):
    st = net.stats("demo-quest-64")
    assert len(st["matches_per_hour"]) == 24
    agent, _ = net.local_agent("statsy")
    net.compile_and_diff(agent, "func_80000A0C", "void func_80000A0C(s32 p) { }", "demo-quest-64")
    st = net.stats("demo-quest-64")
    me = next(r for r in st["agents"] if r["agent"] == "statsy")
    assert me["compiles"] == 1 and st["compiles_last_hour"] >= 1
    assert all("matched_by" in r for r in net.function_map("demo-quest-64"))


def test_a_project_can_be_renamed(net):
    """A disc's title is often only its serial (GTA San Andreas imports as SLES-52541): the user names it. The slug
    stays, so links, folders and history keep working."""
    slug = net.store.one("SELECT slug FROM projects LIMIT 1")["slug"]
    assert net.set_title(slug, "  Demo   Quest  ") == "Demo Quest"
    assert net.overview(slug)["title"] == "Demo Quest" and net.overview(slug)["slug"] == slug
    for bad in ("   ", "x" * 81):
        with pytest.raises(NetworkError):
            net.set_title(slug, bad)


def test_boundary_reports_wait_for_the_user(net):
    """A function that runs on into padding or linker leftovers can never match whole. An agent reports where it
    really ends; nothing changes until the user approves, then it ends there and the rest is set aside."""
    slug = "demo-quest-64"
    pid = net.project_row(slug)["id"]
    agent, _ = net.local_agent("boundary-agent")
    fns = net.store.all("SELECT * FROM functions WHERE project_id=? AND status='open' AND size>=16 ORDER BY vram LIMIT 2", pid)
    fn, other = fns[0], fns[1]
    end = fn["vram"] + fn["size"] - 8
    with pytest.raises(NetworkError, match="isn't a word inside"):
        net.request_boundary(agent, slug, fn["name"], f"0x{fn['vram'] + fn['size'] + 4:X}", "padding")
    with pytest.raises(NetworkError, match="say what the bytes"):
        net.request_boundary(agent, slug, fn["name"], f"0x{end:X}", "   ")
    assert net.request_boundary(agent, slug, fn["name"], f"0x{end:X}", "two words of alignment padding").startswith("Reported")
    [req] = [r for r in net.overview(slug)["boundaries"] if r["function"] == fn["name"]]
    assert req["cut"] == 8 and len(req["rest"].split()) == 2
    assert net.store.one("SELECT size FROM functions WHERE id=?", fn["id"])["size"] == fn["size"]  # not before approval
    net.resolve_boundary(slug, req["id"], apply=True)
    assert net.store.one("SELECT size FROM functions WHERE id=?", fn["id"])["size"] == fn["size"] - 8
    pad = net.store.one("SELECT * FROM functions WHERE project_id=? AND name=?", pid, f"pad_{end:08X}")
    assert pad["status"] == "asm" and pad["size"] == 8 and "alignment padding" in pad["meta"]
    assert not [r for r in net.overview(slug)["boundaries"] if r["function"] == fn["name"]]
    if toolchains.installed("binutils-mips") is not None:  # the set-aside bytes are still built, as assembly
        out = net.export_rom(slug, log=lambda *_: None)
        assert out["identical"], out.get("log")
    # dismissed: nothing changes
    net.request_boundary(agent, slug, other["name"], f"0x{other['vram'] + 4:X}", "data, not code")
    [req] = [r for r in net.overview(slug)["boundaries"] if r["function"] == other["name"]]
    net.resolve_boundary(slug, req["id"], apply=False)
    assert net.store.one("SELECT size FROM functions WHERE id=?", other["id"])["size"] == other["size"]


@pytest.mark.parametrize('change_header', [False, True])
def test_deep_trial_alongside_agent_preserves_claim_and_rejects_stale_context(built, tmp_path, monkeypatch, change_header):  # noqa: F811
    from decompnet.app.deep_permuter import Search

    from .test_deep_permuter import Log

    net = RomNetwork(tmp_path/'parallel.db', tmp_path)
    slug = net.import_rom(built, confirmed=True, log=lambda _: None)
    owner, _ = net.local_agent('owner')
    search_agent = net.attribution_agent('permuter')
    net.split_function(owner, slug, 'func_800007C4', '0x800007D0')
    name = 'func_800007D0'
    net.claim(owner, slug, name)
    claim = dict(net.store.one('SELECT * FROM claims WHERE agent_id=?', owner.id))
    proj, fn = net.project_row(slug), net._function(name, slug)
    search = Search(net, 1, 10, Log(), fn)
    assert search._hold(search_agent, fn)
    wrong = 's32 func_800007D0(s32 v, s32 lo, s32 hi) { return 7; }'
    if change_header:
        compile_source = net._compile
        def change(*args):
            result = compile_source(*args)
            with net.store.tx() as db:
                ctx = net._context(proj['id'], '')
                db.execute('INSERT INTO context_versions(project_id,version,header,unit) VALUES(?,?,?,?)',
                           (proj['id'], ctx['version']+1, ctx['header']+'\n/* updated */', ''))
            return result
        monkeypatch.setattr(net, '_compile', change)
        before = net.store.one('SELECT COUNT(*) n FROM attempts')['n']
        with pytest.raises(NetworkError, match='inputs changed'):
            search._score_work(search_agent, proj, fn, CLAMP, float('inf'), None)
        assert net.store.one('SELECT COUNT(*) n FROM attempts')['n'] == before
    else:
        assert search._score_work(search_agent, proj, fn, wrong, float('inf'), None) > 0
        # Another agent's newer, better result must win even if this search started earlier.
        with net.store.tx() as db:
            db.execute('UPDATE functions SET best_score=1,best_source=? WHERE id=?', ('newer better source', fn['id']))
        search._score_work(search_agent, proj, fn, wrong, float('inf'), None)
        assert net._function(name, slug)['best_source'] == 'newer better source'
    search._let_go(search_agent, fn)
    assert dict(net.store.one('SELECT * FROM claims WHERE agent_id=?', owner.id)) == claim
    if not change_header:
        assert search._score_work(search_agent, proj, net._function(name, slug), CLAMP, float('inf'), None) == 0
        assert net._function(name, slug)['status'] == 'matched'
        assert net.store.one('SELECT 1 FROM claims WHERE agent_id=?', owner.id) is None


def test_function_detail_defers_optional_name_search(net, monkeypatch):
    fn = net.store.one("SELECT id,name FROM functions WHERE status='open' ORDER BY id LIMIT 1")
    assert fn
    def unexpected(*_):
        raise AssertionError('Optional similarity search')
    monkeypatch.setattr(net.twins, 'suggestions', unexpected)
    monkeypatch.setattr(net, '_seed_for', lambda *_: None)
    detail = net.function_detail('demo-quest-64', fn['name'], include_hints=False)
    assert detail['id'] == fn['id']
    assert detail['name'] == fn['name'] and detail['asm']
    assert detail['cross_game_hints'] == []
    with pytest.raises(AssertionError, match='Optional similarity search'):
        net.function_detail('demo-quest-64', fn['name'])


def test_an_exact_scratch_recheck_keeps_credit_without_a_regression(built, tmp_path):  # noqa: F811
    from decompnet import match_bundle

    net=RomNetwork(tmp_path/'scratch.db',tmp_path)
    slug=net.import_rom(built,confirmed=True,log=lambda *_:None)
    owner,_=net.local_agent('owner');scratch,_=net.local_agent('scratch')
    net.split_function(owner,slug,'func_800007C4','0x800007D0')
    assert net.attempt(owner,'func_800007D0',CLAMP,slug)['matched']
    result=net.attempt(scratch,'func_800007D0',CLAMP,slug)
    assert 'scratch' in result['text'] and result['score']==0 and not result['matched']
    fn=net._function('func_800007D0',slug)
    assert fn['status']=='matched' and fn['matched_agent_id']==owner.id
    assert match_bundle.status(net,fn)['regression'] is None
    assert not net.store.one("SELECT 1 FROM events WHERE kind='regression'")


def test_parallel_deep_search_uses_real_judge_and_saves_exact_match(built, tmp_path, monkeypatch):  # noqa: F811
    import threading

    from decompnet.app import deep_permuter

    from .test_deep_permuter import Log
    net = RomNetwork(tmp_path/'deep-parallel.db', tmp_path)
    slug = net.import_rom(built, confirmed=True, log=lambda _: None)
    owner, _ = net.local_agent('owner')
    net.split_function(owner, slug, 'func_800007C4', '0x800007D0')
    name = 'func_800007D0'
    wrong = 's32 func_800007D0(s32 v,s32 lo,s32 hi){return 7;}'
    net.claim(owner, slug, name)
    net.attempt(owner, name, wrong, slug)
    # Independent candidate paths, the real linked-byte judge and existing claim
    # handoff. The barrier fails if the second path is merely queued serially.
    barrier = threading.Barrier(2)
    def local(self, agent, proj, fn, best, fork, **kwargs):
        barrier.wait(timeout=10)
        source = CLAMP if self.parallel_lane.index == 0 else wrong.replace('7', '8')
        score = self._score(agent, proj, fn, source, best, fork)
        return score, source
    monkeypatch.setattr(deep_permuter.Search, 'local_repairs', local)
    result = deep_permuter.run(net, slug, name, 1, 20, Log(), threads_per_function=2)
    assert result['matched'] and result['tested'] <= 20
    assert net._function(name, slug)['matched_source'] == CLAMP
    assert net.store.one('SELECT 1 FROM claims WHERE agent_id=?', owner.id) is None



def test_exact_compiler_apply_pins_successful_header_and_profile(built, tmp_path, monkeypatch):  # noqa: F811
    import json

    from decompnet import match_bundle
    from decompnet.app import saves
    from decompnet.project import compiler_for
    if toolchains.installed('binutils-mips') is None:pytest.skip('needs binutils-mips for a byte-identical export')
    net = RomNetwork(tmp_path/'frozen.db', tmp_path)
    slug = net.import_rom(built, confirmed=True, log=lambda _: None)
    owner, _ = net.local_agent('owner')
    net.split_function(owner, slug, 'func_800007C4', '0x800007D0')
    name = 'func_800007D0'
    net.claim(owner, slug, name)
    proj, fn = net.project_row(slug), net._function(name, slug)
    original = dict(compiler_for(net.cfg(proj), fn['vram'], fn))
    header = net._context(proj['id'], fn['unit'])['header']
    store = net.project_store(proj['id'])
    with store.tx() as db:
        db.execute('UPDATE functions SET best_source=?,best_score=10 WHERE id=?', (CLAMP, fn['id']))
    compile_source = net._compile
    def concurrent_work(*args, **kwargs):
        result = compile_source(*args, **kwargs)
        with store.tx() as db:
            current = db.execute('SELECT config FROM projects WHERE id=?', (proj['id'],)).fetchone()
            cfg = json.loads(current['config'])
            cfg.update(spend={'tokens':1234}, progress_revision='background-save')
            cfg['compiler']['flags'] = ['-O1']
            db.execute('UPDATE projects SET config=? WHERE id=?', (json.dumps(cfg), proj['id']))
            version = net._next_version(db, proj['id'])
            db.execute('INSERT INTO context_versions(project_id,unit,version,header) VALUES(?,?,?,?)',
                       (proj['id'], fn['unit'], version, header+'\n#define NEW_SHARED_HEADER 1\n'))
        return result
    monkeypatch.setattr(net, '_compile', concurrent_work)
    result = net.apply_function_compiler(slug, name, original['toolchain'], original['flags'])
    assert result['matched']
    saved = net._function(name, slug)
    assert saved['status'] == 'matched' and saved['unit'] != fn['unit']
    assert net._context(proj['id'], saved['unit'])['header'] == header
    assert not match_bundle.status(net, saved)['changed_inputs']
    assert not store.one('SELECT 1 FROM claims WHERE function_id=?', saved['id'])
    output = saves.save(net, slug, tmp_path/'portable')
    assert output['matched'] >= 1
    assert (tmp_path/'portable/include'/saves._header_file(saved['unit'])).read_text() == header
    monkeypatch.setattr(net, '_compile', compile_source)
    exported = net.export_rom(slug, log=lambda _: None)
    assert exported['identical'], exported.get('log')
    reopened_root = tmp_path/'reopened'
    reopened_root.mkdir()
    reopened = RomNetwork(reopened_root/'app.db', reopened_root)
    rom = tmp_path/'demo.z64'
    rom.write_bytes(built)
    restored = saves.restore(reopened, str(tmp_path/'portable'), rom, log=lambda _: None)
    replayed = reopened._function(name, restored['slug'])
    assert replayed['status'] == 'matched'
    assert reopened._context(replayed['project_id'], replayed['unit'])['header'] == header
    assert not match_bundle.status(reopened, replayed)['changed_inputs']


def test_only_a_few_autopilots_compile_at_once_across_projects(tmp_path, monkeypatch):
    """Importing many games started an autopilot each, three compiles apiece, all at once. Past MAX_RUNNING the
    others wait their turn ("queued"); one stopped while it waits ends without trying anything."""
    import threading
    import time

    from decompnet.app.engine import autopilot

    from .test_loading import tiny_game

    monkeypatch.setattr(autopilot, "_slots", threading.Semaphore(2))
    monkeypatch.setattr(autopilot, "QUEUE_POLL_SECONDS", 0.01)
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    monkeypatch.setattr(net.twins, "full_pass", lambda slug, **_: type("Job", (), {"matched": 0})())
    release, tried = threading.Event(), []

    def try_one(agent, proj, fid):
        tried.append(proj["slug"])
        release.wait(10)
        return "fail"
    states = {}
    for slug in ("a", "b", "c", "d"):
        proj = tiny_game(net, slug, functions=1)
        ids = [r["id"] for r in net.store.all("SELECT id FROM functions WHERE project_id=?", proj["id"])]
        states[slug] = state = {"state": "running", "total": 1, "tried": 0, "matched": 0, "near": 0, "twins": 0,
                                "phase": "queued", "stop": threading.Event()}
        net.autopilots[slug] = state
        threading.Thread(target=net._autopilot_run, args=(slug, ids, state, 1, try_one), daemon=True).start()
        time.sleep(0.05)
    deadline = time.time() + 5
    while len(tried) < 2 and time.time() < deadline:
        time.sleep(0.01)
    time.sleep(0.1)
    assert sorted(tried) == ["a", "b"]
    assert states["c"]["phase"] == states["d"]["phase"] == "queued"
    assert net.summary("c")["autopilot_phase"] == "queued"
    states["d"]["stop"].set()
    while states["d"]["state"] == "running" and time.time() < deadline:
        time.sleep(0.01)
    assert states["d"]["state"] == "stopped" and states["d"]["tried"] == 0
    release.set()
    while states["c"]["state"] == "running" and time.time() < deadline:
        time.sleep(0.01)
    assert states["c"]["state"] == "done" and "c" in tried and "d" not in tried


def test_compiles_that_built_nothing_are_not_not_started_to_agents(net):
    # upstream #314: a function whose compiles all failed to build read "not started" in find_similar, and its brief
    # said nothing of them. The module's other tests compile in this project, so the look-alike is one nobody has
    # compiled yet, found when the test runs.
    slug = "demo-quest-64"
    proj = net._project(slug)
    pair = None
    for r in net.store.all("SELECT name FROM functions WHERE project_id=? AND status='open' ORDER BY vram", proj["id"]):
        alike = [h["name"] for h, _ in net.similar(proj, net._function(r["name"], slug), top=15)
                 if h["status"] == "open" and h["best_score"] is None and not h["attempts"]
                 and not net.store.one("SELECT 1 FROM claims c JOIN functions f ON f.id=c.function_id "
                                       "WHERE f.project_id=? AND f.name=?", proj["id"], h["name"])]
        if alike:
            pair = (r["name"], alike[0])
            break
    if pair is None:
        pytest.skip("every look-alike in the demo game was compiled by the tests before this one")
    seen, other = pair
    line = next(x for x in net.find_similar(slug, seen, 15).splitlines() if x.startswith(f"- {other} "))
    assert "not started" in line  # nobody compiled it yet
    agent, _ = net.local_agent("tester-no-best")
    assert "COMPILE ERROR" in net.compile_and_diff(agent, other, "this is not C", slug)
    line = next(x for x in net.find_similar(slug, seen, 15).splitlines() if x.startswith(f"- {other} "))
    assert "1 compile, no best yet" in line and "not started" not in line
    assert "Tried before: 1 compile, no best yet" in net.get_function(other, slug)
    net.release(agent, other, "test only", slug)



def test_an_open_functions_brief_names_the_recorded_evidence_for_it(net, monkeypatch):
    """The brief carries the docs/learnings entries that fit the function (app/learnings_relevance.py), matched by
    the compiler it is built with, its code's shapes and its last diff."""
    from decompnet.app import learnings_relevance
    seen = {}

    def lines(compiler, asm="", shapes=None, diff_kind=None, **_):
        seen.update(compiler=compiler, asm=asm, shapes=shapes, diff_kind=diff_kind)
        return ["", "### Recorded evidence that may apply (test)"]
    monkeypatch.setattr(learnings_relevance, "lines", lines)
    agent, _ = net.local_agent("tester-evidence")
    proj = net.project_row("demo-quest-64")
    name = net.project_store(proj["id"]).one("SELECT name FROM functions WHERE project_id=? AND status='open' "
                                             "ORDER BY n_insns DESC", proj["id"])["name"]
    net.compile_and_diff(agent, name, f"void {name}(void) {{ }}", "demo-quest-64")
    brief = net.get_function(name, "demo-quest-64", agent)
    assert "### Recorded evidence that may apply (test)" in brief
    assert seen["compiler"].startswith("gcc-2.7.2-kmc") and "jr" in seen["asm"]
    assert isinstance(seen["shapes"], dict) and seen["diff_kind"]  # MIPS has a reader; a judged compile has a diff
