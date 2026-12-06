"""The port readiness report (docs/PORTING.md, phase 0) on a homemade project: no game, no compiler."""
import hashlib
import json

import pytest

from decompnet import consoles
from decompnet.app import rom_explorer
from decompnet.app.engine import RomNetwork
from decompnet.app.tools import tool_names
from decompnet.consoles.n64.port import audio_library, microcode
from decompnet.port.readiness import describe, readiness

UCODE = (b"RSP Gfx ucode F3DEX       fifo 2.05  Yoshitaka Yasumoto 1998 Nintendo.\0"
         b"RSP Gfx ucode F3DEX.Rej   fifo 2.05  Yoshitaka Yasumoto 1998 Nintendo.\0"
         b"RSP Gfx ucode S2DEX       fifo 2.05  Yoshitaka Yasumoto 1998 Nintendo.\0"
         b"RSP Gfx ucode L3DEX       fifo 2.05  Yoshitaka Yasumoto 1998 Nintendo.\0")

# A matched function that reads data by an automatic name and by a chosen one, calls a function, and writes an
# address as a number (a comment's and a string's don't count).
GAME_C = """
void update(void) {
    /* 0x80001234 in a comment */
    D_80010000 += g_speed;
    *(s32 *)0x80020000 = 1;
    helper("0x80030000");
}
"""


@pytest.fixture
def project(tmp_path):
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    image = bytes(64) + UCODE + bytes(64)
    (tmp_path / "game.z64").write_bytes(image)
    cfg = dict(kind="rom", platform="n64", rom=dict(file="game.z64", sha1=hashlib.sha1(image).hexdigest()),
               segments=[dict(name="main", rom_start=0x40, rom_end=0x100, vram=0x80000400)],
               compiler={"toolchain": "gcc-2.7.2-kmc", "flags": []})
    sdk = {"naming": {"method": "sdk_signature", "name": "osInvalDCache", "source_corpora": ["libultra"]}}
    synth = {"naming": {"method": "sdk_signature", "name": "alSynNew", "source_corpora": ["libultra"]}}
    voice = {"naming": {"method": "sdk_signature", "name": "_allocatePVoice", "source_corpora": ["libultra"]}}
    stray = {"naming": {"method": "sdk_signature", "name": "n_alResampleParam", "source_corpora": ["libultra"]}}
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,arch,big_endian,root,config) VALUES(?,?,?,?,?,?)",
                         ("game", "game", "mips", 1, str(tmp_path), json.dumps(cfg))).lastrowid
        for name, vram, status, source, meta in [
                ("update", 0x80000400, "matched", GAME_C, {}),
                ("helper", 0x80000480, "matched", "void helper(char *s) {}", {}),
                ("boot_stub", 0x80000500, "asm", None, {"asm_code": "hand-written assembly"}),
                ("draw_hud", 0x80000580, "open", None, {}),
                ("osInvalDCache", 0x80000600, "asm", None, sdk),
                ("alSynNew", 0x80000680, "matched", "void alSynNew(void) {}", synth),
                ("alSynDelete", 0x80000690, "matched", "void alSynDelete(void) {}", synth | {"naming": {
                    "method": "sdk_signature", "name": "alSynDelete", "source_corpora": ["libultra"]}}),
                ("_allocatePVoice", 0x800006A0, "matched", "void _allocatePVoice(void) {}", voice),
                # one game function whose code equals an n_audio one by chance doesn't make the game an n_audio game
                ("reset_callback", 0x800006B0, "matched", "void reset_callback(void) {}", stray),
                ("osLooksFamiliar", 0x80000700, "matched", "void osLooksFamiliar(void) {}", {})]:
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,vram,status,matched_source,meta) "
                       "VALUES(?,?,?,?,?,?,?,?)", (pid, name, 32, 8, vram, status, source, json.dumps(meta)))
        db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)",
                   (pid, "g_speed", 0x80010010, 4, "data"))
    yield net, tmp_path
    if hasattr(net, "autosave"):
        net.autosave.close()


def test_report_counts_what_stands_between_the_game_and_a_port(project):
    net, root = project
    before = [tuple(r) for r in net.store.all("SELECT * FROM functions")]
    with net.progress.view():
        report = readiness(net, "game")
    code = report["code"]
    assert report["kit"]["name"] == "libultraship and Torch"
    assert (code["total"], code["c"]) == (10, 7)
    # Library code is what the app proved, never a familiar name: osLooksFamiliar stays the game's own.
    assert (code["replaced"], code["native"]) == (1, 4)
    assert report["names"]["unproven"] == ["osLooksFamiliar"]
    assert report["names"]["game_asm"] == ["boot_stub"] and report["names"]["open"] == ["draw_hud"]
    assert report["data"]["symbols"] == 2 and report["data"]["automatic"] == 1
    assert report["addresses"] == {"functions": 1, "literals": 1, "examples": ["update"]}
    rom = report["rom_data"]
    assert rom["bytes"] == len((root / "game.z64").read_bytes()) - 0xC0 and not rom["scanned"]
    assert "ROM Explorer hasn't scanned it" in " ".join(report["blockers"])
    support = {(g["name"], g["variant"]): g["support"] for g in report["graphics"]}
    assert support == {("F3DEX", ""): "rendered", ("F3DEX", "Rej"): "rendered", ("S2DEX", ""): "check",
                       ("L3DEX", ""): "missing"}
    assert report["audio"]["library"] == "libultra's audio synthesizer"
    text = " ".join(report["blockers"])
    assert "L3DEX 2.05 microcode, which the kit doesn't render" in text and "S2DEX" in text
    assert "1 of the game's own functions are assembly" in text and not report["ready"]
    assert "boot_stub" in describe(report)
    assert [tuple(r) for r in net.store.all("SELECT * FROM functions")] == before  # it reads, never writes


def test_rom_explorer_scan_says_which_bytes_have_no_shape_yet(project, monkeypatch):
    net, _ = project
    regions = [{"kind": "code", "size": 192}, {"kind": "image", "size": 100}, {"kind": "unknown", "size": 40},
               {"kind": "repeated bytes", "size": 8}, {"kind": "audio", "size": 30}]
    monkeypatch.setattr(rom_explorer, "listing", lambda net, slug: {"available": True, "stale": True, "regions": regions})
    with net.progress.view():
        report = readiness(net, "game")
    rom = report["rom_data"]
    assert rom["scanned"] and rom["unshaped"] == 48
    assert rom["kinds"] == {"image": 100, "unknown": 40, "audio": 30, "repeated bytes": 8}
    assert any("can't yet say what 48 bytes" in b and "scan again" in b for b in report["blockers"])
    assert "image 100 bytes" in describe(report)


def test_a_console_without_a_kit_still_gets_the_counts(project, monkeypatch):
    net, _ = project
    monkeypatch.setattr(type(consoles.get("n64")), "port_kit", None)
    with net.progress.view():
        report = readiness(net, "game")
    assert report["kit"] is None and report["graphics"] == []
    assert report["code"]["replaced"] == 0 and report["code"]["library_other"] == 5
    assert report["blockers"][0].startswith("Nintendo 64 has no port kit yet")



def test_microcode_and_audio_readers():
    assert microcode(b"no signatures here") == []
    assert microcode(b"RSP SW Version: 2.0D, 04-01-96\0SGI U64 GFX SW TEAM") == [
        {"name": "Fast3D", "variant": "", "version": "2.0D", "support": "rendered"}]
    assert audio_library(["n_alSynNew", "n_alSynDelete"])["library"] == "libultra's n_audio synthesizer"
    assert audio_library(["MusInitialize", "MusSetMasterVolume"])["library"] == "libmus (MusPlayer)"
    assert audio_library(["MusInitialize", "MusSetMasterVolume", "alSynNew", "alInit", "n_alResampleParam"])[
        "library"] == "libmus (MusPlayer) over libultra's audio synthesizer"
    assert audio_library(["n_alSynNew"])["library"] == ""
    assert audio_library(["main"])["library"] == ""


def test_agents_get_the_report_on_rom_and_project_mode_games():
    assert "port_readiness" in tool_names(fork=False)
    assert "port_readiness" in tool_names(fork=True)


def test_the_kit_says_where_each_libultra_function_comes_from():
    """libultraship defines part of libultra (port.LIBULTRASHIP, read from its source at the commit Torch pins); the
    game's own math compiles for the PC; the rest of libultra's plumbing is the port's glue."""
    from decompnet.consoles.n64.port import LIBULTRASHIP, _sdk_group
    assert {_sdk_group(n) for n in ("osRecvMesg", "osPiStartDma", "osViSetMode", "memcpy", "sqrtf")} == {"replaced"}
    assert {_sdk_group(n) for n in ("guMtxIdent", "guOrthoF", "sins", "__cosf", "__osContDataCrc", "alSynNew")} == {
        "native"}
    assert {_sdk_group(n) for n in ("osSpTaskYielded", "__osLeoResume", "osRomBase", "__osPiAccessQueue")} == {"glue"}
    # the RCP monitor's functions are the SDK's, stubbed for a port: a game's __rmonGetGRegisters, identified by its exact
    # signature, stayed open and the deep permuter searched it
    assert {_sdk_group(n) for n in ("__rmonGetGRegisters", "__rmonSetBreak", "rmonMain", "SetUpForRCPop")} == {"glue"}
    assert _sdk_group("rmonitor_draw") is None
    # the rest of the SDK's names that detection finds (tools/ultralib_signatures.py): debug plumbing is stubbed, the
    # sequence players, display-list helpers and 64-bit runtime compile as the game's C, the scheduler stays its own
    assert {_sdk_group(n) for n in ("__checkHardware_isv", "proutSyncPrintf", "__assert", "IsJump")} == {"glue"}
    assert {_sdk_group(n) for n in ("__CSPVoiceHandler", "__ll_div", "tmemLoad", "spInit", "spX2Draw", "gtDumpTurbo",
                                    "sprintf")} == {"native"}
    assert _sdk_group("__scMain") is None and _sdk_group("spriteCount") is None
    assert _sdk_group("osCreateThread") == "replaced"  # decompdecomp's glue for libultraship has threads
    # libultra's printf is the host's, every helper of its xprintf.c and xldtob.c with it: an N64 game's _Ldunscale,
    # _Genld and _Putfld were left as its own code, so library detection's set-aside never took them
    assert {_sdk_group(n) for n in ("_Printf", "_Litob", "_Ldtob", "_Ldunscale", "_Genld", "_Putfld")} == {"replaced"}
    assert _sdk_group("draw_hud") is None and "osCreateThread" not in LIBULTRASHIP


def test_the_boot_values_follow_the_games_country():
    from decompnet.consoles.n64.port import boot_globals
    tv = lambda code: boot_globals({"rom": {"game_code": code}})[0x80000300][3]
    assert (tv("NVLP"), tv("NSMJ"), tv("NSME"), tv("NABB"), tv("")) == (0, 1, 1, 2, 1)  # PAL, NTSC, NTSC, MPAL
    assert boot_globals({})[0x80000318][1:] == ("uint32_t", 4, 0x800000)  # osMemSize: 8 MB, the Expansion Pak (#3217)


def test_the_play_step_offers_each_runtime_with_what_it_still_needs(project, monkeypatch):
    """WebAssembly plays now; the native runtimes wait for the checklist's steps, and stay closed while
    decompdecomp can't build on them."""
    monkeypatch.setenv("DECOMPNET_RT64_ADAPTER", "/missing/rt64.dylib")
    net, _ = project
    with net.progress.view():
        report = readiness(net, "game")
    runtimes = {r["id"]: r for r in report["runtimes"]}
    assert list(runtimes) == ["wasm", "libultraship", "n64modernruntime"]
    assert runtimes["wasm"]["playable"] and runtimes["wasm"]["missing"] == []
    assert runtimes["libultraship"]["missing"] == ["The game's code in C", "Compiles for a PC", "Links for a PC",
                                                   "Assets extracted"]
    assert "Assets extracted" not in runtimes["n64modernruntime"]["missing"]  # it reads the ROM as it runs
    assert not runtimes["libultraship"]["playable"] and not runtimes["n64modernruntime"]["playable"]
    compatibility, direct = report["build_modes"]
    assert compatibility["id"] == "compatibility" and direct["id"] == "direct"
    first, ship, modern = compatibility["runtimes"]
    assert first["name"] == "decompdecomp runtime" and first["playable"]
    assert not ship["playable"] and not ship["missing"]
    assert not modern["playable"] and "local macOS RT64 adapter" in modern["missing"][0]
    assert direct["runtimes"] == [runtimes["libultraship"], runtimes["n64modernruntime"]]



def test_a_local_rt64_adapter_enables_only_compatibility_play(project, monkeypatch, tmp_path):
    import sys

    if sys.platform != "darwin":
        pytest.skip("The adapter currently uses Metal and a Cocoa window")
    library = tmp_path / "rt64.dylib"
    library.touch()
    monkeypatch.setenv("DECOMPNET_RT64_ADAPTER", str(library))
    net, _ = project
    with net.progress.view():
        modes = readiness(net, "game")["build_modes"]
    compatibility, direct = [next(r for r in mode["runtimes"] if r["id"] == "n64modernruntime") for mode in modes]
    assert compatibility["playable"] and not compatibility["exportable"]
    assert "Metal" in compatibility["summary"]
    assert not direct["playable"] and not direct["exportable"]


def test_a_native_runtime_is_closed_until_decompdecomp_builds_on_it():
    from decompnet.port.readiness import runtimes
    done = {"code": {"open": 0, "game_asm": 0}, "pc": {"failed": 0, "warned": 0},
            "link": {"undefined": 0, "duplicates": []},
            "assets": {"extracted": {"current": True, "mapped": 3, "total": 3}}}
    kit = consoles.get("n64").port_kit
    native = {r["id"]: r for r in runtimes(kit, done)}
    assert native["libultraship"]["missing"] == [] and not native["libultraship"]["playable"]
    pointers = done | {"pc": {"failed": 0, "warned": 4}}  # 64-bit ports lose half of each cast pointer
    assert runtimes(kit, pointers)[2]["missing"] == ["Compiles for a PC"]
    assert runtimes(None, done) == []


def test_calls_that_disagree_with_their_callee_come_from_the_last_build(project):
    """Matched but suspicious: the last WebAssembly build's calls.json, read from the save; nothing before a build."""
    from decompnet.app import saves
    net, _ = project
    with net.progress.view():
        assert readiness(net, "game")["calls"] is None
    repo = saves.default_folder(net, "game")
    (repo / "progress" / "src").mkdir(parents=True)
    (repo / "progress" / "decompdecomp.json").write_text("{}")
    build = repo / "port" / "wasm" / "build"
    build.mkdir(parents=True)
    (build / "calls.json").write_text(json.dumps({"update": [
        {"kind": "void-result", "caller": "update", "callee": "helper"},
        {"kind": "extra-arguments", "caller": "update", "callee": "helper", "passed": 2, "declared": 1}]}))
    with net.progress.view():
        report = readiness(net, "game")
    assert (report["calls"]["functions"], report["calls"]["calls"]) == (1, 2)
    text = " ".join(report["blockers"])
    assert "2 calls in 1 functions disagree with the function they call" in text
    assert "takes a result from a function its C declares void" in text
    assert "update → helper" in describe(report) and "update → helper (2 of 1)" in describe(report)


@pytest.mark.parametrize("console", [c for c in consoles.CONSOLES if c.mode == consoles.ROM], ids=lambda c: c.id)
def test_every_rom_console_gets_the_shared_report(project, console):
    net, _ = project
    with net.store.tx() as db:
        cfg = json.loads(db.execute("SELECT config FROM projects WHERE slug='game'").fetchone()[0])
        cfg['platform'] = console.id
        db.execute("UPDATE projects SET config=? WHERE slug='game'", (json.dumps(cfg),))
    report = readiness(net, 'game')
    assert report['mode'] == 'rom' and report['console'] == console.name
    assert report['code']['total'] == 10


def test_byte_order_findings_come_from_the_recorders_report(project):
    """Port readiness carries the last byte-order report's findings for the Porting tab, and none before one ran."""
    net, root = project
    with net.progress.view():
        assert readiness(net, "game")["byte_order"] is None
    path = root / "build" / "byte-order" / "report.tsv"
    path.parent.mkdir(parents=True)
    path.write_text("# decompdecomp byte-order report 1\nsrc/a.c:9\t4\t5\t3\tsrc/a.c:4/1,src/a.c:5/1\n", encoding="utf-8")
    with net.progress.view():
        order = readiness(net, "game")["byte_order"]
    assert (order["lines"], order["reads"], order["truncated"]) == (1, 5, 0)
    assert order["findings"][0]["writers"][1] == {"file": "src/a.c", "line": 5, "size": 1}
