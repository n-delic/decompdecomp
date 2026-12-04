"""The connector (consoles/__init__.py) and every console that plugs into it.

First what holds for every console without any tool installed (CI checks it on every push): its facts are complete,
its compilers and packs are pinned toolchains, its guides exist, and the ids older projects stored still open them.
"""

import hashlib
import json
import struct
from pathlib import Path

import pytest

from decompnet import arch, consoles, toolchains
from decompnet.app import tools
from decompnet.app.engine import RomNetwork
from decompnet.app.twins import object_prints
from decompnet.network import NetworkError
from decompnet.rom import RomError

from .test_ps2_debug import (
    SHF_ALLOC,
    SHF_EXECINSTR,
    SHT_PROGBITS,
    SHT_STRTAB,
    SHT_SYMTAB,
    STB_GLOBAL,
    STT_FUNC,
    _elf,
    _symbols,
)

ROOT = Path(__file__).resolve().parent.parent
STARTABLE = consoles.startable()


def _guide_exists(topic: str) -> bool:
    return not tools.guide_text(topic).startswith("Guides (call guide")


@pytest.mark.parametrize("console", STARTABLE, ids=[c.id for c in STARTABLE])
def test_every_console_says_everything_the_app_asks(console):
    assert console.name and console.short and console.layout
    assert console.status in (consoles.RECOMMENDED, consoles.BETA) and console.mode in (consoles.ROM, consoles.PROJECT)
    assert arch.get(console.arch).id == console.arch, "its processor is one arch/ knows"
    assert console.compilers and console.default_compiler({}, "") in {c.id for c in console.compilers} | {""}
    if console.mode == consoles.ROM:  # each compiler is a pinned toolchain
        assert all(toolchains.get(c.id) and c.built for c in console.compilers)
        # a console whose export isn't written yet (GBA: ROADMAP.md) has its facts; the conformance test says the gap
        assert console.as_flags and console.image_ext
    for tool, use in console.packs:
        assert toolchains.get(tool) and use
    assert all(_guide_exists(t) for t in (*console.guides, console.compiler_guide) if t)
    assert not console.demo or (ROOT / "projects" / console.demo / "build.py").exists()
    low, high = console.ram
    assert low < high
    described = console.describe()
    assert described["id"] == console.id and described["judge"] == console.judge and described["compilers"]


def test_ids_are_unique_and_public_decomps_have_their_guides():
    ids = [key for c in consoles.CONSOLES for key in (c.id, *c.aliases)]
    assert len(ids) == len(set(ids))
    assert all(_guide_exists(t) for c in consoles.CONSOLES for t in (*c.guides, c.compiler_guide) if t)
    assert {c.id for c in consoles.CONSOLES if c.status == consoles.PUBLIC} >= {"3ds"}  # forks only
    assert "gba" not in {c.id for c in consoles.CONSOLES if c.status == consoles.PUBLIC}  # has its own package now


def test_the_ids_older_projects_stored_still_open_them(tmp_path):
    """The owner's projects: a PC game started from scratch stored "win32" (decomp.dev's id), and ROM projects from
    before configs named their platform are N64 ones."""
    assert consoles.get("win32") is consoles.get("pc")
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    king = {"kind": "fork", "origin": "scratch", "platform": "win32", "version": "king", "ready": True}
    old_rom = {"kind": "rom", "compiler": {"toolchain": "gcc-2.7.2-kmc", "flags": []}, "rom": {}}
    with net.store.tx() as db:
        for slug, cfg in (("king", king), ("old", old_rom)):
            db.execute("INSERT INTO projects(slug, name, root, config) VALUES(?, ?, ?, ?)",
                       (slug, slug, str(tmp_path / slug), json.dumps(cfg)))
    row = net.summary("king")
    assert (row["platform"], row["platform_name"], row["platform_short"], row["layout"]) == \
        ("pc", "Windows PC", "PC", "Ghidra + objdiff")
    assert net.console(net.project_row("old")).id == "n64" and consoles.of(king) is consoles.get("pc")


def test_an_unknown_platform_is_a_console_with_only_its_name():
    other = consoles.get("dreamcast")
    assert other.name == "dreamcast" and not other.mode and not other.features and not other.m2c_target()
    with pytest.raises(RomError, match="public decomp"):
        other.import_game(None, b"")


def test_a_file_no_console_reads_says_which_ones_do():
    with pytest.raises(RomError, match="Nintendo 64.*PlayStation 2.*Windows PC"):
        consoles.identify(bytes(4096))


# files no console reads as its own game: a PC program too small to be one, bytes, nothing
NOT_A_GAME = {"tiny.exe": b"MZ" + bytes(0x3A) + b"\x40\0\0\0" + b"PE\0\0" + bytes(0x100),
              "bytes.bin": bytes(range(256)) * 300, "empty.bin": b""}


@pytest.mark.parametrize("console", STARTABLE, ids=[c.id for c in STARTABLE])
def test_a_file_that_isnt_a_consoles_game_has_no_identity_of_its_own(console, tmp_path):
    """Rooms (forkroom.game_identity) and the ROM library ask every console in turn which game a file is: one that
    raises for a file that isn't its own stops the consoles after it from being asked (the Xbox did, so a PC game's
    room couldn't be joined)."""
    for name, data in NOT_A_GAME.items():
        (tmp_path / name).write_bytes(data)
        assert console.identity(tmp_path / name) is None, name


def test_a_file_no_console_has_an_identity_for_is_its_own_bytes(tmp_path):
    """The game a member joining a room has, as the room checks it: a PC game is its file's own SHA-1."""
    from decompnet.app.forkroom import game_identity

    for name, data in NOT_A_GAME.items():
        (tmp_path / name).write_bytes(data)
        assert game_identity(tmp_path / name) == hashlib.sha1(data).hexdigest(), name


def test_a_psp_cso_is_not_taken_for_a_gamecube_disc():
    """Both start with CISO: a GameCube/Wii CISO goes on with its block size, a PSP .cso with its header's size."""
    from decompnet.consoles.gc_wii import scratch

    gc_ciso = b"CISO" + struct.pack("<I", 0x200000) + b"\x01\x01\x00" + bytes(0x100)
    psp_cso = b"CISO" + struct.pack("<IQIBB", 0x18, 0x4000000, 0x800, 1, 0) + bytes(0x100)
    assert scratch.disc_kind(gc_ciso) == "packed"
    assert scratch.disc_kind(psp_cso) is None
    assert consoles.identify(gc_ciso) is consoles.get("gc")


def test_mips_code_in_a_forks_object_isnt_judged_without_its_console():
    """A fork's objects don't say their console, and which registers carry arguments depends on it (the PS2's EABI
    passes them in t0-t3): a MIPS function there isn't set aside as hand-written, though its console would."""
    stub = struct.pack("<4I", 0x24030010, 0x0000000C, 0x03E00008, 0)  # li v1, 0x10; syscall; jr ra; nop
    symtab, strtab = _symbols([("stub", 0, len(stub), STB_GLOBAL, STT_FUNC, 1)])
    obj = _elf([(".text", SHT_PROGBITS, SHF_ALLOC | SHF_EXECINSTR, 0, stub, 0),
                (".symtab", SHT_SYMTAB, 0, 0, symtab, 3), (".strtab", SHT_STRTAB, 0, 0, strtab, 0)])
    assert object_prints(obj)["stub"].asm == ""
    assert "system call" in consoles.get("ps2").asm_reason(stub)


# ---------------------------------------------------------------------------------------------- conformance
# Then every console's whole path on its homemade demo game (projects/<demo>/): build it, tell its file is that
# console's, import it, judge a function's matching C (score 0) and wrong C (not 0), draft one, and rebuild the game
# byte for byte where the console can. A console's demo build writes build/demo.json: the game it made and every
# symbol's address, so the test knows which of the project's (unnamed) functions is which. It skips, saying what's
# missing, where a compiler or tool isn't installed: CI installs the free ones (N64's KMC GCC, the PS2's EE-GCC).

DEMO_GAME = ROOT / "projects" / "demo-n64" / "original" / "game.c"  # the Demo Quest game every demo is built from
ZLIB = ROOT / "projects" / "zlib-n64" / "original"  # zlib 1.1.4's sources, in git
# needs nothing but s32, which every project's first header has (clamp_s32 before it runs into the N64's exit())
FUNCTION = "abs_s32"
WRONG = ("-v : v", "-v : v + 1")  # still compiles, other code
DEMOS = [c for c in STARTABLE if c.demo]


def _missing(console) -> list[str]:
    import shutil

    def there(tool: str) -> bool:
        try:
            tc = toolchains.get(tool)
            return tc.supported and toolchains.installed(tool) is not None
        except toolchains.ToolchainError:  # a program on PATH, not a toolchain
            return shutil.which(tool) is not None
    def stopped(tool: str) -> str | None:
        """Installed but unable to start here: wine, Rosetta, or a Linux runner nobody prepared (the PS2's)."""
        try:
            return toolchains.runtime_error(tool)
        except toolchains.ToolchainError:  # a program on PATH
            return None
    missing = [t for t in console.demo_tools if not there(t)]
    missing += [why for t in console.demo_tools if t not in missing and (why := stopped(t))]
    # Read the demo's own prerequisites, including consoles added after this test.
    build = ROOT / "projects" / getattr(console, "demo", "") / "build.py"
    if build.is_file() and "zlib-n64" in build.read_text() and not ZLIB.exists():
        missing.append("zlib (projects/zlib-n64/prepare.py)")
    return missing


@pytest.fixture(scope="module", params=DEMOS, ids=[c.id for c in DEMOS])
def demo(request, tmp_path_factory):
    import subprocess
    import sys

    console = request.param
    if (missing := _missing(console)):
        pytest.skip(f"{console.name}'s demo needs {', '.join(missing)}")
    folder = ROOT / "projects" / console.demo
    key = folder / "build" / "demo.json"
    if not key.exists():
        subprocess.run([sys.executable, str(folder / "build.py")], check=True)
    built = json.loads(key.read_text())
    game = folder / "build" / built["game"]
    work = tmp_path_factory.mktemp(console.id)
    net = RomNetwork(work / "app.db", work)
    slug = net.import_rom(game, confirmed=True, log=lambda *_: None)
    return console, net, slug, game, built["symbols"]


def _function(net, slug: str, symbols: dict, name: str) -> tuple[str, str]:
    """(the project's name of the demo's function `name`, its C under that name)."""
    import re

    from decompnet.forks import csource

    address = next(a for s, a in symbols.items() if re.sub(r"^[_@]|@\d+$", "", s) == name) & ~1  # (a Thumb function)
    pid = net.project_row(slug)["id"]
    row = net.store.one("SELECT name FROM functions WHERE project_id=? AND vram=?", pid, address) or next(
        r for r in net.store.all("SELECT name FROM functions WHERE project_id=?", pid) if f"{address:08x}" in r["name"].lower())
    plain = re.sub(r"^[_@]|@\d+$", "", row["name"])  # (a PC function's name says its calling convention)
    return row["name"], csource.get(DEMO_GAME.read_text(), name).replace(f"{name}(", f"{plain}(", 1)


def test_the_demo_is_its_consoles_and_imports(demo):
    console, net, slug, game, _ = demo
    assert consoles.identify(game) is console
    ov = net.overview(slug)
    assert ov["platform"] == console.id and ov["functions"] >= 15
    assert ov.get("ready", True), ov.get("needs")


def test_a_machine_draft(demo):
    from decompnet import seeds
    from decompnet.forks import ghidra

    console, net, slug, _, symbols = demo
    compiler = net.overview(slug)["compiler"]["toolchain"]
    if not (console.m2c_target(compiler) and seeds.available()) and not (console.mode == consoles.PROJECT and ghidra.available()):
        pytest.skip(f"no draft decompiler for {console.name} here (m2c, or Ghidra for PC)")
    name, _ = _function(net, slug, symbols, FUNCTION)
    agent, _ = net.local_agent("draft-agent")
    brief = net.claim(agent, slug, name)
    assert "draft" in brief.lower() or "m2c" in brief, brief[-1500:]
    net.release(agent, name, "", slug)


def test_matching_c_scores_zero_and_wrong_c_does_not(demo):
    console, net, slug, _, symbols = demo
    name, source = _function(net, slug, symbols, FUNCTION)
    agent, _ = net.local_agent("conformance-agent")
    net.claim(agent, slug, name)
    wrong = net.attempt(agent, name, source.replace(*WRONG), slug)
    assert not wrong["matched"] and wrong["score"] not in (None, 0), wrong["text"]
    right = net.attempt(agent, name, source, slug)
    assert right["matched"] and right["score"] == 0, right["text"]


def test_compiler_detection_scores_a_near_match_under_the_consoles_other_profiles(demo):
    """profile_detection: a near-match's saved C judged under every other installed profile of its console, through
    the same engine the deep permuter uses; nothing about the function's compiler changes."""
    from decompnet.app import deep_permuter, deep_profile_sweep, profile_detection

    console, net, slug, _, symbols = demo
    if console.mode != consoles.ROM:
        pytest.skip(f"{console.name}: project mode builds each file with its own compiler (ROADMAP.md)")
    name, source = _function(net, slug, symbols, "checksum_save")
    agent, _ = net.local_agent("detection-agent")
    net.claim(agent, slug, name)
    near = net.attempt(agent, name, source.replace("(sum << 5) + sum", "(sum << 4) + sum"), slug)
    net.release(agent, name, "", slug)
    proj, fn = net.project_row(slug), net._function(name, slug)
    if near["matched"] or not profile_detection.near_match(fn):
        pytest.skip(f"the edited C scores {near['score']} on {console.name}: not a near-match")
    chosen, *_ = profile_detection.candidates(net, proj, fn, deep_profile_sweep.profiles(net, proj, fn))
    if not chosen:
        pytest.skip(f"{console.name} has one compiler installed here")
    before = net.cfg(proj)["compiler"]

    class Log(list):
        def __call__(self, line):
            self.append(line)

        def check_cancel(self):
            pass

        def progress(self, value):
            pass
    log = Log()
    search = deep_permuter.Search(net, 1, len(chosen) + 8, log, fn)
    assert deep_profile_sweep.run(search, agent, proj, fn, fn["best_source"]) is False
    assert search.tested >= 1 and any("near-match" in line for line in log), log
    assert any(line.startswith("Profile ") for line in log), log
    fresh = net._function(name, slug)
    assert fresh["status"] == "open" and net.cfg(net.project_row(slug))["compiler"] == before


def test_the_game_rebuilds_byte_for_byte(demo):
    console, net, slug, _, _ = demo
    if consoles.EXPORT in console.features:
        res = net.export_rom(slug, log=lambda *_: None)
    elif consoles.REBUILD_CHECK in console.features:
        res = net.forks.check_rom(slug, log=lambda *_: None)
    else:
        pytest.skip(f"{console.name} has no export yet (ROADMAP.md)")
    assert res["identical"], res.get("log") or res.get("detail")


@pytest.mark.parametrize('demo', [c for c in DEMOS if c.mode == consoles.ROM and arch.get(c.arch).boundary_instruction],
                         indirect=True, ids=lambda c:c.id)
def test_guided_boundary_evidence_reads_the_original_demo_without_claiming_or_matching(demo):
    """The same original-byte review adapter serves every mapped MIPS ROM console."""
    from decompnet.app import boundary_evidence
    console,net,slug,_,_=demo
    if console.mode != consoles.ROM or arch.get(console.arch).boundary_instruction is None:
        pytest.skip('Guided boundary evidence needs a mapped ROM extent adapter (ROADMAP.md).')
    fn=net.store.one('SELECT * FROM functions WHERE project_id=? AND size>=16 AND vram IS NOT NULL '
                     'AND rom_offset IS NOT NULL AND gone_mark IS NULL ORDER BY id LIMIT 1',net.project_row(slug)['id'])
    if fn is None:pytest.skip('Demo has no mapped instruction extent.')
    # Retain the fixture's original layout for the other demo features in this file.
    try:
        with net.store.tx() as db:
            db.execute('UPDATE functions SET size=4,n_insns=1,target=? WHERE id=?',(fn['target'][:4],fn['id']))
        packet=boundary_evidence.read(net,slug,fn['name'])
        assert packet['start']==fn['vram'] and packet['end']==fn['vram']+4
        assert any(line['address']==packet['end'] for line in packet['assembly'])
        assert 'Indirect calls' in packet['limits'] and packet['segment']['start']<=packet['start']
        assert not net.store.one('SELECT 1 FROM claims WHERE function_id=?',fn['id'])
    finally:
        with net.store.tx() as db:
            db.execute('UPDATE functions SET size=?,n_insns=?,target=? WHERE id=?',
                       (fn['size'],fn['n_insns'],fn['target'],fn['id']))


def test_rom_explorer_reads_the_imported_image_without_changing_targets(demo):
    from decompnet.app import rom_explorer

    console,net,slug,game,_=demo
    # A project-mode game is explored when its own game file is found by its SHA-1 (the GameCube demo's main.dol);
    # without one it says what is missing.
    explorable=console.mode==consoles.ROM or rom_explorer._source(net,net.project_row(slug)) is not None
    assert explorable or console.id!='gc'
    if not explorable:
        with net.progress.view(), pytest.raises(NetworkError,match='ROM Explorer'):
            rom_explorer.listing(net,slug)
        return
    class ScanLog:
        def __call__(self,line):pass
        def progress(self,value):pass
        def check_cancel(self):pass
    with net.progress.view():
        proj=net.project_row(slug)
        before=[tuple(r) for r in net.project_store(proj['id']).all('SELECT name,target,status FROM functions WHERE project_id=?',proj['id'])]
        rom_explorer.run(net,slug,ScanLog())
        report=rom_explorer.listing(net,slug)
        assert report['available'] and not report['stale']
        assert sum(r['size'] for r in report['regions'])==report['size']
        assert report['regions'][0]['start']==0 and report['regions'][-1]['end']==report['size']
        row=report['regions'][0]
        assert rom_explorer.detail(net,slug,row['id'],report['image_hash'])['preview']
        assert report['loader_flow']['supported']==bool(arch.get(proj['arch']).asset_flow)
        preview=rom_explorer.asset_preview(net,slug,dict(region=row['id'],image_hash=report['image_hash'],
            options=dict(format='rgba5551-be',width=1,height=1,offset=row['start'])))
        assert preview['data_url'].startswith('data:image/png;base64,')
        inspected=rom_explorer.asset_inspect(net,slug,dict(region=row['id'],image_hash=report['image_hash'],action='model',options=dict(offset=0),model_settings=dict(count=1)))
        assert len(inspected['vertices'])==1 and not inspected['edges']
        guessed=rom_explorer.asset_inspect(net,slug,dict(region=row['id'],image_hash=report['image_hash'],action='textures',options=dict(offset=0,width=8,height=16)))
        assert guessed['candidates'] and len(guessed['candidates'])<=16
        import threading
        from types import SimpleNamespace

        from decompnet.app import asset_agents
        identity=asset_agents.prepare(net,slug,dict(mode='range',start=0,end=report['size']))
        investigator,_=net.local_agent('demo-asset-investigator')
        session=SimpleNamespace(id='demo-assets',slug=slug,label='Demo investigator',model='fixture',stop=threading.Event(),options=dict(task='assets',asset_run=identity))
        asset_agents.bind(net,session,investigator)
        packet=json.loads(asset_agents.claim(net,investigator,slug))
        assert packet['region']['kind']!='code' and packet['claim_token']
        asset_agents.defer(net,investigator,slug,packet['region']['id'],packet['claim_token'],'Inspect original bytes','Recorded demo-only evidence; no type inferred.')
        asset_agents.stop(net,slug,SimpleNamespace(sessions={}))


        assert before==[tuple(r) for r in net.project_store(proj['id']).all('SELECT name,target,status FROM functions WHERE project_id=?',proj['id'])]
