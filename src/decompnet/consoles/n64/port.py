"""The N64's port kit: libultraship and Torch (docs/PORTING.md).

libultraship reimplements libultra's API over a PC window, renders the game's display lists with its own copy of
the RSP's graphics commands, and reads assets from an archive that Torch extracts from the user's ROM. What the
readiness report needs from it: which libultra functions it replaces, which graphics microcode it renders, and how
to read the microcode a game loads.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from .. import PortKit, PortRuntime

# Nintendo's graphics microcode signs itself in the ROM: "RSP Gfx ucode F3DEX       fifo 2.05  Yoshitaka Yasumoto
# 1998 Nintendo." Super Mario 64's Fast3D signs as "RSP SW Version: 2.0D, 04-01-96". Audio microcode has no
# signature; the audio library the game links says which commands it sends.
_GFX = re.compile(rb"RSP Gfx ucode ([A-Za-z0-9]+)(?:\.([A-Za-z]+))?\s+(fifo|xbus)?\s*(\d\.\d\d)")
_FAST3D = re.compile(rb"RSP SW Version: (\d\.\d[A-Z]?)")

# Which command sets libultraship's interpreter covers. Variants (.Rej, .NoN, fifo, xbus) send the same commands,
# so the family decides. S2DEX's 2D commands are only partly there (backgrounds and sprites as the community's
# ports needed them), and the lighter F3DLX and F3DLP are F3DEX's commands with less precision, not yet tried:
# the game's own use has to be tried. Families not listed are not in the kit.
_RENDERED = {"Fast3D": "rendered", "F3D": "rendered", "F3DEX": "rendered", "F3DEX2": "rendered",
             "F3DLX": "check", "F3DLX2": "check", "F3DLP": "check", "S2DEX": "check", "S2DEX2": "check"}


def microcode(image: bytes) -> list[dict]:
    """The graphics microcode a ROM carries, each once: [{"name", "variant", "version", "support"}]."""
    found, seen = [], set()
    for m in _GFX.finditer(image):
        name = m.group(1).decode()
        key = (name, m.group(2), m.group(4))
        if key in seen:
            continue
        seen.add(key)
        found.append({"name": name, "variant": (m.group(2) or b"").decode(), "version": m.group(4).decode(),
                      "support": _RENDERED.get(name, "missing")})
    for m in _FAST3D.finditer(image):
        version = m.group(1).decode()
        if ("Fast3D", None, version) not in seen:
            seen.add(("Fast3D", None, version))
            found.append({"name": "Fast3D", "variant": "", "version": version, "support": "rendered"})
    return found


SCHEDULER = re.compile(r"osCreateScheduler$|osSc[A-Z]\w*$|__sc[A-Z]\w*$")
# libultra's RCP monitor (rmon/: the debugger stub of the debug libraries and the exception path), and the helpers only
# it calls. A port never runs a debugger over the RCP; the SDK's own names, so never a game's code.
RMON = re.compile(r"_{0,2}rmon[A-Z]\w*$|(CleanupFromRCPop|SetUpForRCPop|ClearTempBreakpoint|SetTempBreakpoint|MonitorInitBreak|IsJump|LoadStoreSU|LoadStoreVU|NotImplemented|__isExp)$")


def _sdk_group(name: str) -> str | None:
    """Where a libultra or C library function goes in the port: "replaced" (libultraship, decompdecomp's glue for it
    or the host's C library has it), "native" (the game's copy compiles for the PC as it is: math, the synthesizer), "glue" (console
    plumbing libultraship doesn't have: the port's own glue supplies it, a main loop in place of threads, RSP tasks
    handed to the renderer and the mixer, stubs for the 64DD), or None (the game's own code)."""
    bare = name.lstrip("_")
    # The SDK's sample scheduler (sched.c: osCreateScheduler, osScAddClient, __scMain...) isn't libultra: a game
    # compiles it as its own code, so its copy runs. A packed shooter's was left out as "glue" the web host has
    # none of, and its main loop waited for a scheduler that was never made. This is about the port only: an
    # unmatched copy named by library detection is still SDK code (`Console.sdk_sample_code`), run recompiled.
    if SCHEDULER.match(name):
        return None
    # (before the "other" names: library detection set the monitor aside only when this answered, and a game's
    # __rmonGetGRegisters, named from the SDK's exact signature, stayed open for agents and the deep permuter)
    if RMON.match(name) or name in _DEBUG_GLUE:
        return "glue"
    if name in _MATH:  # before the C library: libultra's __cosf is its own, not the host's cosf
        return "native"
    # (libultra's printf is the host's: _Printf and every helper of its xprintf.c and xldtob.c; an N64 game's _Ldunscale,
    # _Genld and _Putfld were left as its own code, and deep passes spent whole budgets on them)
    if name in LIBULTRASHIP or name in GLUE_PROVIDES or bare in _LIBC or name in _OS_INTERNAL or re.match(r"(Printf|Litob|Ldtob|Ldunscale|Genld|Putfld)$", bare):
        return "replaced"
    if (re.match(r"gu[A-Z]", bare) or name in _MATH or re.match(r"(n_)?al[A-Z]|Mus[A-Z]", bare)
            or name in _SYNTH_INTERNAL or name in _LIBRARY_C):
        return "native"
    if re.match(r"os[A-Z]", bare):
        return "glue"
    return None


# What libultraship's libultra layer defines (src/libultraship/libultra/*.cpp at Kenix3/libultraship a3f1e102, the
# commit Torch builds against): the rest of libultra's API is the game's own C (math) or the port's glue.
LIBULTRASHIP_COMMIT = "a3f1e102e1ed50a3f536fbca2e6e412170e7320b"
LIBULTRASHIP = frozenset({
    "__osCurrentTime", "__osEventStateTab", "__osMaxControllers", "__osMotorAccess", "osAiGetLength",
    "osAiSetNextBuffer", "osCartRomInit", "osContGetReadData", "osContInit", "osContStartReadData",
    "osCreateMesgQueue", "osCreatePiManager", "osCreateViManager", "osEPiStartDma", "osEepromLongRead",
    "osEepromLongWrite", "osEepromProbe", "osEepromRead", "osEepromWrite", "osGetCount", "osGetTime",
    "osInvalDCache", "osInvalICache", "osJamMesg", "osMapTLB", "osMotorInit", "osPiReadIo", "osPiStartDma",
    "osPiWriteIo", "osRecvMesg", "osSendMesg", "osSetEventMesg", "osSetTime", "osSetTimer", "osViBlack",
    "osViGetCurrentFramebuffer", "osViGetNextFramebuffer", "osViSetEvent", "osViSetMode", "osViSetSpecialFeatures",
    "osViSetXScale", "osViSetYScale", "osViSwapBuffer", "osVirtualToPhysical", "osWritebackDCache",
    "osWritebackDCacheAll"})
# What decompdecomp's own glue for libultraship adds (port_glue/threads.c): the game's threads kept as threads, one
# running at a time as on the N64, with message queues that wait (libultraship's never do; its os_mesg is replaced).
GLUE = Path(__file__).with_name("port_glue")
GLUE_PROVIDES = frozenset({"osCreateThread", "osStartThread", "osStopThread", "osDestroyThread", "osSetThreadPri",
                           "osGetThreadPri", "osGetThreadId", "osYieldThread"})
# libultra's own math, pure computation: the game's copy compiles for the PC (libultraship declares some, defines
# none); the controller CRCs are the same kind of code
_MATH = frozenset({"sins", "coss", "__sinf", "__cosf", "__osContAddressCrc", "__osContDataCrc"})
# The C library functions the host answers by name (host.c defines each: tests/test_n64_port_host.py checks). What it doesn't
# define stays the game's own copy, compiled as it is: a list entry the host lacks was left out of the build and stubbed to
# nothing (every strncmp said "equal"), and `rand`'s sequence, printf's formatting and the division helpers are the game's
# own code to run, not something the host's C library gives the same results for.
_LIBC = frozenset({"bcopy", "bzero", "bcmp", "memcpy", "memset", "memmove", "memcmp", "strlen", "strcpy",
                   "strncpy", "strcmp", "strncmp", "strcat", "strchr", "sqrt", "sqrtf", "fabs", "fabsf",
                   "sin", "cos", "sinf", "cosf", "floor", "floorf", "ceil", "ceilf", "sins", "coss",
                   "abs", "ldexpf", "frexpf"})
# libultra's own static helpers, named in its source without its prefixes: the VI manager's thread and the
# Controller Pak's file system checks (libultraship does both), and the synthesizer's (compiled with it).
_OS_INTERNAL = frozenset({"viMgrMain", "corrupted", "corrupted_init"})
# The SDK's debug and development plumbing (the kmc, IS-Viewer and MSP print and debug hosts, the gdb stub's page-table
# and packet helpers, exception preambles, the assert and error handlers, the RAM ROM loader, the motor and RSP task
# address helpers): a port has no such hardware, so it stubs them. Read from the exact names of ultralib's src/debug,
# src/host, src/error, src/io and src/os that library detection finds in a game.
_DEBUG_GLUE = frozenset({"__assert", "clear_IP6", "kdebugserver", "send", "send_packet", "string_to_u32",
                         "__commonErrorHandler", "createWaitPtQueue", "getPT", "getPT_wait", "putPT", "kmcErrorHandler",
                         "_MakeMotorData", "_VirtualToPhysicalTask", "ramromMain", "__checkHardware_isv",
                         "__checkHardware_kmc", "__checkHardware_msp", "__ptException", "__ptExceptionPreamble",
                         "handle_CpU", "isPrintfInit", "is_proutSyncPrintf", "msp_proutSyncPrintf", "send_mesg",
                         "kmc_proutSyncPrintf", "proutSyncPrintf", "proutSprintf"})
# libultra's remaining own C that compiles as the game's, like the math and the synthesizer: the sequence and sound
# players and the bank patching (src/audio), the display-list helpers (src/gu: fsin, fcos, get3x3, kernel, tmemLoad,
# stuffDisplayList), the 64-bit and string helpers of src/libc that the host's C library doesn't have (the compiler's
# __ll_* and __ull_* runtime, ldiv, lldiv, sprintf, blkclr). The sprite and turbo libraries (sp*, gt*) are listed by
# name, never by a prefix a game's own functions share. The scheduler (sched.c) stays the game's own code, see SCHEDULER.
_LIBRARY_C = frozenset({
    "_DivS32ByF32", "__CSPHandleMIDIMsg", "__CSPHandleMetaMsg", "__CSPHandleNextSeqEvent", "__CSPPostNextSeqEvent",
    "__CSPRepostEvent", "__CSPVoiceHandler", "__getTrackByte", "__handleMIDIMsg", "__handleMetaMsg",
    "__handleNextSeqEvent", "__lookupSoundQuick", "__readVarLen", "__seqpVoiceHandler", "__setUsptFromTempo",
    "_bnkfPatchBank", "_bnkfPatchInst", "_bnkfPatchSound", "_bnkfPatchWaveTable", "_handleEvent", "_removeEvents",
    "_sndpVoiceHandler", "read16", "read32", "read8", "readVarLen", "__createSpeedParam", "createSpeedParam",
    "init_lpfilter", "fcos", "fsin", "get3x3", "kernel", "stuffDisplayList", "tmemLoad", "tmemLoad_A", "tmemLoad_B",
    "__d_to_ll", "__d_to_ull", "__f_to_ll", "__f_to_ull", "__ll_bit_extract", "__ll_bit_insert", "__ll_div",
    "__ll_lshift", "__ll_mod", "__ll_mul", "__ll_rem", "__ll_rshift", "__ll_to_d", "__ll_to_f", "__ull_bit_extract",
    "__ull_div", "__ull_divremi", "__ull_rem", "__ull_rshift", "__ull_to_d", "__ull_to_f", "_blkclr", "blkclr",
    "ldiv", "lldiv", "sprintf", "drawbitmap", "gtDumpTurbo", "gtStateSetOthermode",
    *(f"sp{x}{f}" for x in ("", "X", "X2") for f in ("Init", "Draw", "Finish", "Move", "Scissor", "SetZ")),
    "spClearAttribute", "spColor", "spHide", "spScale", "spSetAttribute", "spShow"})
_SYNTH_INTERNAL = frozenset({"_allocatePVoice", "_freePVoice", "_collectPVoices", "__allocParam", "__freeParam",
                             "_timeToSamples", "_timeToSamplesNoRound", "__nextSampleTime", "_decodeChunk",
                             "_loadOutputBuffer", "_loadBuffer", "_saveBuffer", "_filterBuffer", "_doModFunc",
                             "_getRate", "_getVol", "_pullSubFrame", "_init_lpfilter", "__postNextSeqEvent",
                             "__setInstChanState", "__resetPerfChanState", "__initFromBank", "__initChanState",
                             "__lookupVoice", "__lookupSound", "__mapVoice", "__unmapVoice", "__vsDelta",
                             "__vsVol", "__vsPan", "__seqpReleaseVoice", "__seqpStopOsc", "__voiceNeedsNoteKill"})


def audio_library(names) -> dict:
    """Which audio library a game links, from its functions' names, and what the port needs for it. A family counts
    from two functions: one function's code can equal a library's by chance (a signature, one short body)."""
    names = set(names)
    count = {"n_audio": sum(n.startswith("n_al") for n in names),
             "synth": sum(bool(re.match(r"_*al[A-Z]", n)) for n in names),
             "libmus": sum(n.startswith(("Mus", "__Mus")) for n in names)}
    synth = ("libultra's n_audio synthesizer" if count["n_audio"] >= max(2, count["synth"]) else
             "libultra's audio synthesizer" if count["synth"] >= 2 else "")
    library = " over ".join(x for x in ("libmus (MusPlayer)" if count["libmus"] >= 2 else "", synth) if x)
    if not library:
        return {"library": "", "need": "No known audio library is named yet: name the game's audio functions first, "
                                        "or it plays its own way and needs its own port."}
    return {"library": library,
            "need": f"{library} compiles for the PC as it is; the audio commands it sends to the RSP need a mixer on "
                    "the CPU in the port."}


# Torch's `gbi` names the command set its display-list reader decodes; the lighter variants send F3DEX's commands.
_GBI = {"Fast3D": "F3D", "F3D": "F3D", "F3DEX": "F3DEX", "F3DLX": "F3DEX", "F3DLP": "F3DEX", "F3DEX2": "F3DEX2",
        "F3DLX2": "F3DEX2"}
_ABOUT = {"archive": "an archive the game's own code unpacks (Torch can't inflate it), kept whole",
          "audio": "audio: sample banks and sequences the game's audio library reads",
          "data": "data the game reads from the cartridge"}


def torch_files(game: dict, entries: list[dict]) -> dict[str, str]:
    """The game's Torch config (config.yml, keyed by the ROM's SHA-1, as Torch picks the config for a ROM) and its
    assets, one BLOB per resource for now: Torch extracts each to the archive libultraship reads."""
    gbi = next((_GBI[g["name"]] for g in game["graphics"] if g["name"] in _GBI), "F3DEX")
    slug = game["slug"]
    config = (f"# {game['title']}: written by decompdecomp from ROM Explorer's map (docs/PORTING.md, phase 2).\n"
              "# Offsets and sizes only: Torch reads the bytes from your own ROM.\n"
              f"{game['sha1']}:\n  name: {_quote(game['title'])}\n  path: {slug}\n  config:\n    gbi: {gbi}\n"
              f"    sort: OFFSET\n    output:\n      binary: {slug}.o2r\n      headers: include\n      code: src\n")
    lines = [f"# The ROM's data outside its code, {len(entries)} resources. Kinds are ROM Explorer's.", ""]
    for e in entries:
        holds = ", ".join(f"{kind} {size:,}" for kind, size in e["holds"].items())
        lines.append(f"# {_ABOUT[e['group']]}. Holds: {holds}"
                     + (f". Loaded by: {', '.join(e['loaders'])}" if e["loaders"] else ""))
        lines += [f"{e['name']}:", "  type: BLOB", f"  offset: 0x{e['offset']:X}", f"  size: 0x{e['size']:X}",
                  f"  symbol: {e['name']}", ""]
    return {"config.yml": config, f"{slug}/rom.yml": "\n".join(lines)}


def torch_extract(assets, image, out, log=print):
    """Run the pinned Torch on the asset map (`assets`: config.yml and its folders) and the user's own ROM: the
    .o2r archive libultraship reads, written into `out`."""
    import subprocess
    from pathlib import Path

    from ... import limits, toolchains
    from ...hostenv import NO_WINDOW
    toolchains.ensure("torch", log=log)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.o2r"):
        old.unlink()
    argv = [str(toolchains.binary("torch")), "o2r", "-s", str(assets), "-d", str(out), str(image)]
    try:
        done = subprocess.run(limits.capped(argv), cwd=out, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=900, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Torch took longer than 15 minutes to extract the assets.") from None
    archives = sorted(out.glob("*.o2r"))
    if done.returncode or not archives:
        said = [line for line in (done.stdout + done.stderr).splitlines()
                if "[error]" in line or "[warning]" in line or "[critical]" in line]
        why = ("Torch found no config for this ROM: the asset map is keyed by the ROM's SHA-1, and this file's "
               "isn't the one the project recorded. Write the asset map again." if not done.returncode else
               f"Torch stopped (exit code {done.returncode}).")
        raise RuntimeError(why + ("\n" + "\n".join(said[-12:]) if said else ""))
    return archives[0]


# A resource in an .o2r is a 0x40-byte header (its type at 4, little-endian, so "OBLB" reads "BLBO") then its body;
# a BLOB's body is its size and its bytes.
_BLOB = b"BLBO"


def torch_resources(archive) -> dict:
    """{resource name: the bytes it holds} for the BLOBs in an .o2r (a ZIP); other types aren't read yet."""
    import struct
    import zipfile
    out = {}
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            data = z.read(info)
            if len(data) >= 0x44 and data[4:8] == _BLOB:
                size = struct.unpack_from("<I", data, 0x40)[0]
                out[info.filename.rsplit("/", 1)[-1]] = data[0x44:0x44 + size]
    return out


def boot_globals(cfg: dict) -> dict:
    """What the N64's boot code leaves at 0x80000300 for libultra (os.h's osTvType ... osAppNMIBuffer), with the
    values a port gives them: the game's TV system from its game code's country letter, a cartridge, a cold boot, the
    standard 4 MB (a game that looks for the Expansion Pak sees none)."""
    country = (cfg.get("rom", {}).get("game_code") or "    ")[3:4]
    tv = 0 if country in "PDFISUXY" and country else 2 if country == "B" else 1  # PAL 0, NTSC 1, MPAL 2
    return {0x80000300: ("osTvType", "int32_t", 4, tv), 0x80000304: ("osRomType", "int32_t", 4, 0),
            0x80000308: ("osRomBase", "uint32_t", 4, 0xB0000000), 0x8000030C: ("osResetType", "int32_t", 4, 0),
            0x80000310: ("osCicId", "int32_t", 4, 0), 0x80000314: ("osVersion", "int32_t", 4, 0),
            0x80000318: ("osMemSize", "uint32_t", 4, 0x800000), 0x8000031C: ("osAppNMIBuffer", "uint8_t", 64, 0)}


# libultra's rspboot, the program the RSP starts every task with, as every game links it: the microcode text follows it.
RSPBOOT = bytes.fromhex("09000419 20010fc0 8c220010 20030f7f 20071080 40870000 40820800 40831000")


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'



def rt64_adapter() -> Path | None:
    """The explicitly configured development adapter for Apple desktop Play."""
    if sys.platform != "darwin":
        return None
    from ... import toolchains

    local = toolchains.root() / "rt64-adapter/libdecompnet-rt64.dylib"
    bundled = Path(sys.executable).parent.parent.parent / "Frameworks/rt64/libdecompnet-rt64.dylib"
    override = os.environ.get("DECOMPNET_RT64_ADAPTER")
    candidates = (Path(override).expanduser(),) if override else (bundled, local)
    return next((library for library in candidates if library.is_absolute() and library.is_file()), None)


def recomp_ui_library() -> Path | None:
    """recomp-ui's menu model for the game's own window, if tools/build_recomp_ui.py has built it: the configured
    override (DECOMPNET_RECOMP_UI), else the toolchains folder's copy. Without it the window's built-in menu runs."""
    from ... import toolchains

    name = "libdecompnet-recomp-ui" + (".dylib" if sys.platform == "darwin" else ".so")
    override = os.environ.get("DECOMPNET_RECOMP_UI")
    candidates = (Path(override).expanduser(),) if override else (toolchains.root() / "recomp-ui" / name,)
    return next((library for library in candidates if library.is_absolute() and library.is_file()), None)


def runtime_sdk_patterns(image: bytes, hosted: set[str]):
    from .port_relocated import patterns

    return patterns(image, hosted)


def _renderer_selftest() -> dict | None:
    from .render_selftest import run_selftest
    return run_selftest()


KIT = PortKit(
    name="libultraship and Torch",
    summary="libultra's API, a renderer for the game's display lists, input and saves (libultraship); the assets "
            "extracted from your own ROM into an archive (Torch).",
    sdk_group=_sdk_group,
    microcode=microcode,
    audio=audio_library,
    asset_map=torch_files,
    boot=0x1000,  # the header and IPL3, which the console's boot ROM runs
    extract=torch_extract,
    resources=torch_resources,
    boot_globals=boot_globals,
    coprocessor_boot=RSPBOOT,
    wasm=Path(__file__).parent / "port_wasm",
    runtime_sdk_patterns=runtime_sdk_patterns,
    renderer_selftest=_renderer_selftest,
    runtimes=(
        PortRuntime("wasm", "WebAssembly",
                    "decompdecomp’s built-in graphics, audio, input, and N64 services.",
                    modes=("compatibility",), built_for=("compatibility",)),
        PortRuntime("libultraship", "libultraship",
                    "libultra APIs and Fast3D graphics, with the game’s assets extracted by Torch.",
                    needs=("code", "compiles", "links", "assets"), modes=("compatibility", "direct")),
        PortRuntime("n64modernruntime", "N64ModernRuntime",
                    "libultra threads and timers, RT64 graphics, and ROM access at runtime.",
                    needs=("code", "compiles", "links"), modes=("compatibility", "direct"), native_adapter=rt64_adapter,
                    compatibility_summary="RT64 graphics in a Metal window, with decompdecomp’s game execution, "
                                          "input, audio, and saves."),
    ),
)
