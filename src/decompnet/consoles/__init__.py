"""The connector: how decompdecomp talks to a console. Every console is a package in this folder (consoles/n64/,
consoles/ps1/, consoles/ps2/, consoles/ps3/, consoles/ps4/, consoles/psp/, consoles/gba/, consoles/gc_wii/, consoles/pc/, consoles/xbox/,
consoles/nds/) whose
`__init__.py` makes a `Console`
below and fills in its parts; the list at the end of this file registers them. The rest of the app (the engine, briefs, twins, the agents' tools
and prompts, the export, the GUI's API) asks the console of a project, `consoles.get(platform)`, and never compares
console names. A person or an agent working on PS2 support reads consoles/ps2/ and this file, nothing else.

A console works in one of two modes:
- ROM: decompdecomp splits the game itself (splat, rom/split.py), and the judge links each compiled candidate at the
  function's real address and compares the bytes (rom/match.py). The console reads its file (`read_game`), names its
  compilers and flags, and may add code splat's own look misses (`add_code`). N64, PS1, PS2, PS3, PSP and GBA (whose
  splitter and judge are still being ported: ROADMAP.md).
- PROJECT: decompdecomp generates the community's kind of project for the game (a git tree with an objdiff.json),
  and objdiff judges each function in the project's own build (forks/, app/forkengine.py). The console makes the
  project (`create_project`) and points its build at the pinned tools (`tool_args`). PS4, GameCube, Wii, PC, Xbox and DS.

What's the processor's and not the console's (relocations, disassembly, hand-written assembly, the readers for the
compiler map and C++ classes) is in arch/. Adding a console: copy consoles/template/, fill in its parts, add a demo
game in projects/, add it to CONSOLES below, and make tests/test_consoles.py pass (CONTRIBUTING.md has the steps).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .. import arch, toolchains
from ..rom import Picked, RomError

# status: how ready a console is for a full decomp you can port and mod (the GUI and the README show it)
RECOMMENDED = "recommended"  # the most tested path, from import to a project that builds the game
BETA = "beta"  # works, but no real game has been rebuilt with it whole yet
PUBLIC = "public"  # only forks of public decomps: decompdecomp can't start its games from scratch
# mode: how a game of it is decompiled (the module docstring says more)
ROM = "rom"
PROJECT = "project"
JUDGES = {ROM: "link and compare", PROJECT: "objdiff"}
# features a console has beyond the basics (with its processor's, arch.COMPILER_MAP and the rest)
EXPORT = "export"  # "Export project" writes a tree that rebuilds the game byte for byte
REBUILD_CHECK = "rebuild_check"  # the project's build can be checked against the user's copy (Overview: rebuild)
HEAD_BYTES = 0x10000  # how much of a file sniff sees: a CD's file system starts at 0x9318 in a raw image


@dataclass(frozen=True)
class Compiler:
    """A compiler a console's games were built with."""
    id: str  # ROM mode: a toolchain in toolchains.toml; PROJECT mode: a version the project's build knows ("GC/1.3.2")
    name: str  # what the app shows: "KMC GCC 2.7.2"
    built: str = ""  # which games it built, for Setup: "many third-party N64 games"
    guess: str = ""  # what read_game calls it when a program looks built by it ("KMC", "EEGCC-2.95.2")
    target: str = ""  # processor for compiler versions that differ within one console (PC x86 and x64)
    automatic: bool = True  # routine comparisons; experimental profiles remain available by explicit selection
    released: int = 0  # the year its build first existed (0: not recorded); a project that names its game's year never uses a newer one


@dataclass(frozen=True)
class PortRuntime:
    """Host services for a port, with the build modes it can or is planned to support."""
    id: str  # "wasm", what Play is asked for
    name: str  # "libultraship"
    summary: str  # one sentence: what it is, what it gives
    needs: tuple = ()  # the readiness steps it waits for: "code", "compiles", "links", "assets" (port/readiness.py)
    modes: tuple[str, ...] = ("direct",)  # Build modes offered in the runtime picker
    built_for: tuple[str, ...] = ()  # Build modes currently supported by decompdecomp
    native_adapter: object = None  # () -> path to the optional desktop adapter, or None when unavailable
    compatibility_summary: str = ""  # Host services used only by the compatibility build


@dataclass(frozen=True)
class PortKit:
    """The library a finished game of a console is ported to a PC with (docs/PORTING.md): libultraship and Torch
    for the N64. What the port readiness report asks of it; a console with no kit has `port_kit = None`."""
    name: str  # "libultraship and Torch"
    summary: str  # one sentence on what it gives a port
    sdk_group: object  # function name -> "replaced" (the kit or the host has it), "native" (compiles as is), "glue"
    # (console plumbing the kit lacks: the port's own glue supplies it) or None (the game's own)
    microcode: object = None  # the image's bytes -> [{"name", "variant", "version", "support"}], or None
    audio: object = None  # the game's function names -> {"library", "need"}, or None
    asset_map: object = None  # (game facts, resources from port/asset_map.py) -> {file name: text}, or None
    boot: int = 0  # bytes at the image's start that the console's boot reads, never the game: in no resource
    extract: object = None  # (asset map folder, image, output folder, log) -> the archive the extractor wrote
    resources: object = None  # archive -> {resource name: the bytes it holds}, for checking each against the image
    boot_globals: object = None  # project config -> {address: (libultra name, C type, size, value)}: what the
    # console's boot leaves in low memory, which a port defines with those values
    coprocessor_boot: bytes = b""  # how the coprocessor's boot microcode begins in a ROM (the N64's rspboot): it and
    # the microcode after it are data the C only points at, which a port's renderer replaces: a placeholder
    wasm: object = None  # the WebAssembly build's console part (port/wasm/): a folder with host.c, the host that
    # runs the game's translated C (threads, DMA, the hardware's registers), and the library's prototypes
    # (libultra.sigs: each a name, a return type and parameter types, tab-separated); None: no such build yet
    runtimes: tuple = ()  # PortRuntime each, the order the Porting runtime picker offers them
    runtime_sdk_patterns: object = None  # (owned image bytes, hosted SDK names) -> verified runtime patterns
    renderer_selftest: object = None  # () -> {ok, cells, picture, size, cell} or None (no C compiler): draws a homemade
    # test picture through the port's software renderer; the Porting tab's Renderer self-test card. None: no such test


class Console:
    """One console: the facts below, and the parts the app calls. A part a console doesn't need keeps the default
    here, which does nothing or says the console can't do it."""

    def __init_subclass__(cls, **kw) -> None:
        """A console that takes kits lists the compilers it has itself (`fixed_compilers`) and gets those of the
        user's copies besides, so `compilers` is the list for the computer it runs on (every caller then sees a project's
        MSVC/own-9.0.30729 as a compiler of its console, with no caller knowing about kits)."""
        super().__init_subclass__(**kw)
        if "compilers" in cls.__dict__ and cls.kits:
            cls.fixed_compilers = cls.compilers
            cls.compilers = property(lambda self: (*self.fixed_compilers, *self.kit_compilers()))

    def kit_compilers(self) -> tuple[Compiler, ...]:
        """The compilers in the copies of its kits the user set up (kits.compilers), as its projects name them (ROM
        mode: by their version, which project.compiler_config runs from the user's copy; a PROJECT console's build
        has its own naming and overrides this). A copy that runs like a pinned compiler (OwnCompiler.like) is the
        console's only when that compiler is."""
        from .. import kits

        mine = {c.id for c in self.fixed_compilers}
        return tuple(Compiler(c.version, c.name, "your own copy") for c in kits.compilers(self.kits)
                     if not c.like or c.like in mine)

    rust_desktop_judge = False  # ordinary ROM candidates can use the native attempt worker
    rust_deep_judge = ''  # the processor the gateway's deep judge links this console's misses for ('arm'); MIPS: rust_desktop_judge
    id = ""  # what project configs store as their platform ("n64")
    name = ""  # what the app calls it: "Nintendo 64"
    short = ""  # where space is short (the sidebar): "N64"
    aliases: tuple[str, ...] = ()  # other ids older configs or public decomps use for it ("win32" for "pc")
    status = PUBLIC  # RECOMMENDED, BETA or PUBLIC
    arch = ""  # its processor, an id in arch/ ("mips")
    asset_argument_count = 4  # register arguments read by the processor's asset-flow adapter
    asset_calls: dict = {}  # console-specific named transfer contracts, appended to shared libc contracts
    cpu_variant: str = ""  # a variant of it capstone can't decode, read by arch/'s own reader ("allegrex": the PSP's)
    big_endian = False
    mode = ""  # ROM, PROJECT, or "" (only public decomps)
    layout = ""  # what a game started from scratch becomes, for the GUI: "splat", "dtk-template"
    compilers: tuple[Compiler, ...] = ()  # the first is the default, unless default_compiler says another
    import_note = ""  # compiler/setup guidance before importing a project
    donor_layout = False  # review exact same-ROM donor function spans and locally decoded overlays
    import_error = ""  # a host restriction that prevents importing on this computer
    packs: tuple[tuple[str, str], ...] = ()  # (toolchain, what it's for): more that Setup offers for it
    kits: tuple[str, ...] = ()  # the kits users bring that it takes (kits/: an SDK, a compiler only it came in)
    guides: tuple[str, ...] = ()  # guide topics worth reading first (files in its guides/ folder or app/guide/)
    m2c = ""  # m2c's target for drafts of its code, without the language ("mipsee-gcc"); "" when m2c can't read it
    compiler_guide = ""  # the guide on matching what most of its games were built with ("mwcc"): see up_front_guide
    compiler_family = ""  # their family, when a project names no toolchain (a fork): the permuter's weights ("mwcc")
    ram = (0, 0)  # where its programs' code and data live: words in this range read as pointers
    demo = ""  # its homemade demo game: a folder in projects/ whose build.py makes it (tests/test_consoles.py)
    demo_tools: tuple[str, ...] = ()  # what building and importing the demo needs: toolchains, or programs on PATH
    own_features: frozenset[str] = frozenset()  # EXPORT, REBUILD_CHECK
    port_kit: PortKit | None = None  # what a finished game is ported with (docs/PORTING.md); None: no kit yet
    # the console's reversing emulator: a module with run(rom, vis, ...) -> its Run, as consoles/n64/emulator has, which
    # runs the user's own ROM headless with breakpoints (app/emulator_watch.py, the watch_in_emulator tool); None: none yet
    emulator: object = None
    runtime_asset_script: bool = False  # ROM Explorer can observe a user-directed controller sequence
    runtime_controller_pak: bool = False  # the observation can use an isolated empty controller pak
    # its static recompiler: a module with TOOL, recompile(program, rom, segments, functions, out, log, stop),
    # folder(root), load(root) and RecompError, as consoles/n64/recomp has (app/recompile.py); None: none yet
    recompiler: object = None
    # PROJECT mode: its import recognises code that isn't the game's own (library code, an SDK, the C runtime) and
    # sets it aside, so the import asks what the project covers and create_project takes `scope` (forks/project.py)
    sets_aside = False
    sdk_corpus = ""  # optional public binary fingerprint corpus; local SDK archives work on every console
    # a table of library signatures the app ships, from the library rebuilt byte for byte from public source (the
    # N64's from decompals/ultralib: tools/ultralib_signatures.py), loaded like an indexed SDK (app/sdk_builtin.py)
    sdk_table = ""
    # more such tables, each its own corpus: what no public source rebuilds, from the SDK's own archives as hashes
    # and names only, like decomp-toolkit's GameCube corpus (the N64's n_audio: tools/naudio_signatures.py)
    sdk_tables: tuple[str, ...] = ()
    # TOML catalog of common SDK globals (fixed hardware/boot addresses + relocatable SDK globals)
    sdk_globals_table = ""
    # TOML catalog of the SDK's functions: library and plain-English description, given to each project function
    # named after one or proven to be one (app/sdk_functions.py)
    sdk_functions_table = ""
    # optional TSV mapping SDK function (fingerprint, size) -> (reloc_index, addend, global_name)
    sdk_global_relocs_table = ""
    # PROJECT mode: choices the import asks about besides the compiler and scope, as (id, question, ((value, text), ...))
    # with the first value the default; create_project takes each as a keyword (Xbox: ltcg)
    import_options: tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...] = ()
    # ROM mode's export: the assembler's flags for its processor, the rebuilt image's extension, and what every
    # assembly file of the export starts with
    as_flags: tuple[str, ...] = ()
    reference_tools: tuple[str, str, str] = ()  # pinned toolchain, assembler and linker for verified splat references
    # ROM mode, a program that's an ELF: the platform splat's config names, when it isn't the PS2's (splat's
    # create_config reads ELF programs as PS2 ones: rom/split.py)
    splat_platform = ""
    image_ext = ".bin"
    asm_preamble = '.include "macro.inc"\n.set noat\n.set noreorder\n.section .text, "ax"\n'

    def __init__(self, **facts):
        for key, value in facts.items():  # a console with only facts (consoles/public.py)
            if not hasattr(type(self), key):
                raise TypeError(f"a console has no fact {key!r}")
            setattr(self, key, value)

    def __repr__(self) -> str:
        return f"<console {self.id}>"

    def generate_objdiff(self, project, config_path, config, log=print) -> bool:
        """A supported splat build can acquire ROM-derived reference objects after its first verified build."""
        if not self.reference_tools:
            return False
        from ..forks.splatrefs import generate

        return generate(project, config_path, config, self, log=log)

    @property
    def features(self) -> frozenset[str]:
        """What it can do beyond the basics: its own features and its processor's readers."""
        return self.own_features | arch.get(self.arch).features

    @property
    def joins_functions(self) -> bool:
        """Whether its projects can join functions (PC and DS): Console.join_functions is its own."""
        return type(self).join_functions is not Console.join_functions

    @property
    def reports_boundaries(self) -> bool:
        """Whether its projects can report where a function ends (PC): function_extent and cut_function are its own.
        A ROM project's boundary reports are its processor's (arch.BOUNDARIES in features)."""
        return (type(self).function_extent is not Console.function_extent
                and type(self).cut_function is not Console.cut_function)

    @property
    def reads_classes(self) -> bool:
        """Whether its processor's code has C++ classes to read (arch.CLASSES: MIPS and x86)."""
        return arch.CLASSES in self.features

    @property
    def reads_structs(self) -> bool:
        """Whether its processor's code has struct layouts to read (arch.STRUCTS: MIPS and x86)."""
        return arch.STRUCTS in self.features

    @property
    def file_compilers(self) -> bool:
        """Whether its projects' source files each have a compiler (PC, DS, GameCube and Wii): Console.file_compiler is
        its own."""
        return type(self).file_compiler is not Console.file_compiler

    @property
    def judge(self) -> str:
        return JUDGES.get(self.mode, "objdiff")

    # ------------------------------------------------------------------ starting a project from the user's game

    def asset_regions(self, image, *, context=None, check=lambda: None, progress=lambda _: None):
        return []  # consoles can recognize structurally validated native asset containers

    def asset_preview(self, data, asset, selection):
        return None  # native assets can resolve validated image, audio, model or metadata selections

    def asset_scene(self, image, asset, selection, assets):
        return None  # optional linked preview, inside the original-image hash guard

    def asset_decode(self, data):
        return None  # None delegates to the common preview codecs

    def fix_rom_checksum(self, image: bytes) -> bytes:
        """Recompute any cartridge/image boot checksum after a shifted rebuild (N64 CIC CRC, etc.)."""
        return image

    def sniff(self, head: bytes, file: bytes | Path) -> bool:
        """Whether the file the user picked is a game of this console (`head`: its first HEAD_BYTES)."""
        return False

    def import_game(self, net, file: bytes | Path, *, toolchain: str | None = None, flags: list[str] | None = None,
                    name: str = "", log=print, scope: str | None = None, options: dict | None = None,
                    on_new_rom=None) -> str:
        """Start a project from the user's own copy of the game; returns its slug. The mode's way by default.
        `scope`: what the project covers, where the console sets library code aside (`sets_aside`); else ignored.
        `options`: answers to `import_options` (others are ignored)."""
        if self.mode == ROM:
            return net.import_split(self, self.read_game(file, name), toolchain=toolchain, flags=flags, log=log,
                                    on_new_rom=on_new_rom)
        if self.mode == PROJECT:
            path = Path(file) if isinstance(file, (str, Path)) else net.saved_file(file, name or self.upload_name(file))
            known = toolchain if toolchain in {c.id for c in self.compilers} else None  # (a ROM console's id: not ours)
            chosen = {k: v for k, v in (options or {}).items() if k in {o[0] for o in self.import_options}}
            return net.forks.create_scratch(path, self, compiler=known, log=log,
                                            scope=scope if self.sets_aside else None, options=chosen)
        raise RomError(f"{self.name or 'these'} games can't be started from scratch in this version: continue a public "
                       "decomp of the game instead")

    def upload_name(self, data: bytes) -> str:
        """PROJECT mode: what a game sent as bytes is called on disk."""
        return "game.bin"

    def program_in(self, folder: Path) -> Path | None:
        """The game's file in a folder the user pointed at, when this console's games are folders (a PC game's .exe
        and its DLLs); None: not one of its games."""
        return None

    def display_title(self, name: str, info: dict) -> str:
        """A stored project's display name; consoles may resolve old serial-only names offline."""
        return name

    # ROM mode

    def read_game(self, file: bytes | Path, name: str = "") -> Picked:
        """The program to split from the user's file, with what its header says (title, sha1, compiler_guess...)."""
        raise RomError(f"{self.name} games aren't split here")

    def default_compiler(self, info: dict, splat_guess: str) -> str:
        """Which compiler built the game, from what its program says (info["compiler_guess"]) or splat's guess."""
        by_guess = {c.guess: c.id for c in self.compilers if c.guess}
        return by_guess.get(info.get("compiler_guess", ""), self.compilers[0].id if self.compilers else "")

    def default_flags(self, toolchain: str, gp: int) -> list[str]:
        """A compiler's flags for a game of this console (`gp`: the game's $gp value, 0 when it keeps no data
        $gp-relative: small_gp)."""
        return list(toolchains.get(toolchain).flags)

    def initial_compiler_ranges(self, functions: list, compiler: dict) -> list[dict]:
        """The compiler ranges a split knows already, for code only another of the console's compilers builds (GBA:
        its ARM functions). `compiler`: the one the rest of the game gets."""
        return []

    # flags search_flags tries on its games beyond what its compiler family's search does ("-mminimal-toc")
    flag_extras: tuple[str, ...] = ()

    def game_flags(self, cfg: dict, toolchain: str) -> list[str]:
        """More flags a game of it was built with, as its import read them from the program (cfg["rom"]): a PS3 game
        whose code keeps a minimal TOC. None by default."""
        return []

    def splat_create_config(self, args, workdir, log):
        """Create the initial splat configuration for a copied image."""
        from ..rom.split import _splat

        return _splat(args, workdir, log)

    def add_code(self, config: Path, workdir: Path, image: str, picked: Picked, log=print) -> str:
        """Before splat splits: code its own look misses (segments loaded later, overlays), added to its config.
        Returns the image splat reads."""
        return image

    def runtime_audit_candidates(self, root, cfg, image, segments, functions, log, candidates=(), checkpoint=None):
        """Optional game-run evidence for audit leads; other consoles need a runtime adapter."""
        return []

    def executable_audit_bodies(self, image, candidates):
        """Execution-backed audit entries safe to offer to this console's staged missed-code search."""
        return []

    def called_audit_bodies(self, image, candidates):
        """Audit entries a detected function calls, with closed flow: offered only when the user accepts called
        candidates (Add missed functions' opt-in). [] where the console has no staged missed-code search."""
        return []

    def donor_text_regions(self, image: bytes) -> list:
        """Original code regions with separate module-relative addresses."""
        return []

    def donor_candidate_review(self, code: bytes, vram: int, *, region=None, offset=None) -> str | None:
        """Why a donor body needs manual CPU-code review, or None when independently corroborated."""
        return 'This console has no CPU-code evidence reader for donor bodies.'

    def prepare_donor_function(self, fn, region, offset, *, native=False) -> dict:
        """Attach validated loader metadata to a recovered function, and return it for storage."""
        return {}

    def missed_functions(self, config: Path, image: bytes, log=print, known=(), *, prepare_split=None,
                         checkpoint=None, expected_config=None, executed_bodies=(), runtime_observations=()) -> list[tuple[int, int, int]] | None:
        """ROM mode: in a project that exists, the functions its split left as data that an import would now find,
        written into splat's `config` as code segments and returned as (rom_start, rom_end, vram), one function each
        (N64: consoles/n64/code.py). None when the console has no such search yet (ROADMAP.md)."""
        return None

    def observe_indirect_calls(self, image_path, image, functions, log=print):
        """Collect console-specific runtime evidence when the console supports it."""
        return {'observations': [], 'complete': None}

    def preserve_reimport_entries(self, net, project, result, image, rows, log=print):
        """Optionally stage old entries that a new split missed; other consoles need an adapter."""
        return 0

    def rebind_reimport_source(self, fn, source):
        """Optionally adapt saved source to newly established loader bindings before rejudging."""
        return source

    def retry_reimport_source(self, net, project, fn, source):
        """Optionally prove a second saved-source candidate after reimport."""
        return None

    def import_table_ranges(self, image, segments):
        """Additional load mappings for jump-table evidence during ROM import."""
        return ()

    def overlay_images(self, image: bytes, segments: list[dict]) -> list[tuple[int, int, int]]:
        """(rom_start, vram, vram_end) of each overlay as the game's own table records it, its data included. Only a
        proven table counts: the judge reads a function's own overlay up to `vram_end` with it. A console whose split
        gets whole overlays from the disc (PS1, PS2) has their data in the segments already."""
        return []

    def loader_images(self, image: bytes, segments: list[dict]) -> list[tuple[int, int, int]]:
        """(rom_start, vram, vram_end) of each file the game's own loader code copies to a fixed address, read from
        that code and its table in the ROM. The judge reads the data of a function inside such a file from it,
        whatever address the split gave the function."""
        return []

    def import_pointer_is_data(self, image, offset):
        """Recognise a word whose native container gives it a data role."""
        return False

    def import_coprocessor_overlays(self, image):
        """Return proven coprocessor source and overlay spans for import evidence."""
        return ()

    def import_encoded_payload(self, image, offset, *, check=lambda: None):
        """Return a validated encoded span and decoded bytes around a possible pointer."""
        return None

    def import_nonpointer_ranges(self, image, segments):
        """Return proven payload ranges that cannot contain function pointers."""
        return ()

    def split_game(self, workdir: Path, picked: Picked, *, symbols: list[str] | None = None, log=print):
        """ROM mode: split the program into functions and data (splat, rom/split.py); a console whose games another
        splitter finds overrides this."""
        from ..rom import split

        return split.split_rom(workdir, picked.filename, self, picked, log=log, symbols=symbols)

    def target_from_row(self, fn: dict, cfg: dict):
        """ROM mode: a function's target from what the project stored (its bytes, and the addresses it refers to)."""
        import json

        from ..rom import match

        return match.RomTarget(fn["name"], fn["vram"], fn["target"],
                               match.RomTarget.relocs_from_json(json.loads(fn["relocs"])),
                               cfg.get("big_endian", True), cfg.get("gp", 0))

    def target_from_split(self, fn, resolve, big_endian: bool, gp: int):
        """ROM mode: a just-split function's target, with the address behind every reference its assembly names."""
        from ..rom import match

        return match.target_from_split(fn, resolve, big_endian, gp)

    def target_object(self, fn: dict, cfg: dict, symbols):
        """ROM mode: a function's target as the object the diff and look-alikes read, in its processor's terms."""
        from ..rom import match

        return match.canonical_target(self.target_from_row(fn, cfg), symbols)

    def link_function(self, obj: bytes, name: str, target, symbols, read):
        """ROM mode: link a compiled candidate at the function's address and compare it with the game's bytes."""
        from ..rom import match

        return match.link(obj, name, target, symbols, read)

    def export_overlay(self, target):
        """Return the checked cartridge placement for an independently loaded function."""
        return None

    def separate_overlay_reference(self, binding, number):
        """Return a separate source name for the same loader binding, where supported."""
        return binding

    def overlay_data_reference(self, binding, offset, number):
        """Name a defined object at an offset within a loader binding, where supported."""
        return None

    def overlay_cartridge_placement(self, fn, cfg):
        """Return loader metadata for a stored row with a verified placement."""
        return None

    def overlay_metadata_updates(self, image, cfg, rows):
        """Yield fresh metadata for existing functions after checking the original loader records."""
        return ()

    def rebuild_overlays(self, image, entries):
        """Put compiled overlay text back in the cartridge using its loader format."""
        if entries:
            raise ValueError('This console cannot rebuild exported overlays.')
        return image

    def function_asm(self, fn) -> str:
        """ROM mode: a function's assembly, as the project stores and shows it."""
        from ..rom import split

        return split.function_asm(fn)

    def function_insns(self, fn) -> int:
        """ROM mode: how many instructions a just-split function has."""
        return len(fn.lines)

    def function_meta(self, fn) -> dict:
        """ROM mode: what a function's row must keep besides its bytes (GBA: whether it's Thumb)."""
        if getattr(fn,'entry_aliases',None):
            return {'asm_code': 'The closed body has an independent assembly entry inside its extent.'}
        return {}

    def function_target_meta(self, fn) -> dict:
        """Additional target facts that require rejudging saved C when they change."""
        return {}

    def function_status(self, fn) -> str:
        """ROM mode: the status a just-split function starts with (GBA: hand-written helpers are 'asm')."""
        return "asm" if getattr(fn,'entry_aliases',None) else "open"

    def instruction_size(self, fn) -> int:
        """ROM mode: how many bytes one of a function's instructions is (MIPS 4; GBA 2 in Thumb, 4 in ARM)."""
        return 4

    def function_from_row(self, row: dict):
        """ROM mode: a stored function row as the splitter's function object."""
        return self.parse_function(row["name"], row["asm"], row["unit"])

    def parse_function(self, name: str, text: str, segment: str):
        """ROM mode: a function from the assembly a project stored (function_asm's form)."""
        from ..rom import split

        return split.function_from_text(name, text, segment)

    def split_function(self, fn: dict, at: int, new_name: str):
        """ROM mode: cut a stored function in two at `at` (the head keeps the name, the tail gets `new_name`)."""
        from ..rom import split

        return split.split_function(self.function_from_row(fn), at, new_name)

    def function_at(self, rom: bytes, addr: int, limit: int, name: str, *, rom_offset: int | None = None,
                    segment: str = ""):
        """ROM mode: a function the splitter missed, at `addr` (ROM `rom_offset`, in `segment`), up to `limit` (an
        address), or None when the bytes there aren't code. Splat's consoles are MIPS (rom/split.py); the GBA and
        PS3 read their own."""
        if self.arch != "mips" or rom_offset is None:
            return None
        from ..rom import split

        return split.function_at(rom, rom_offset, addr, limit, name, segment, self.big_endian)

    def join_saved_functions(self, rows: list[dict], start: int, end: int, read):
        """ROM mode: join a saved layout's functions back into the first one (saves.py)."""
        from ..rom import split

        return split.join_saved_functions([self.function_from_row(row) for row in rows], start, end, read)

    def target_arch(self, fn) -> str:
        """ROM mode: the processor's mode a function's code is in (GBA: "thumb" or "arm"; else the console's)."""
        return self.arch

    def export_project(self, net, slug: str, out: Path, log=print) -> dict:
        """ROM mode: write a tree that rebuilds the game and check it against the user's copy (rom/export.py)."""
        from ..rom.export import export_rom

        return export_rom(net, slug, out, self, log=log)

    def export_asm(self, text: str) -> str:
        """ROM mode's export: a file of spimdisasm's assembly as GNU as reads it. What it can't read as spimdisasm
        writes it (coprocessor 2's instructions), or would place elsewhere (8-byte data), becomes the raw words it is."""
        from ..arch.mips import raw_cop2, raw_doubles  # (splat's consoles are MIPS)
        from ..arch.mips_export import backward_delay_highs, full_low_addends

        # Inferred code can include link instructions whose source is also their destination.
        # GNU as rejects them; the rebuild still needs the original bytes.
        def link_word(match: re.Match) -> str:
            word = int.from_bytes(bytes.fromhex(match[2]), "big" if self.big_endian else "little")
            source = (word >> 21) & 31
            link_branch = word >> 26 == 1 and source == 31 and ((word >> 16) & 31) in (16, 17, 18, 19)
            self_link = (word & 0xFC1F07FF) == 9 and source == ((word >> 11) & 31)
            if link_branch or self_link:
                return f"{match[1]}.word 0x{word:08X}"
            return match[0]

        text = re.sub(r"^(\s*/\*\s*[0-9A-Fa-f]+\s+[0-9A-Fa-f]{8}\s+([0-9A-Fa-f]{8})\s*\*/[ \t]*)[^\n]+",
                      link_word, text, flags=re.M)
        text = full_low_addends(backward_delay_highs(text, self.big_endian))
        return raw_doubles(raw_cop2(text, self.big_endian), self.big_endian)

    def find_gp(self, image: bytes, program: bytes, segments: list) -> int:
        """$gp as the game sets it, when splat didn't say (0: the game keeps no data $gp-relative)."""
        return 0

    def debug_info(self, program: bytes, known: set[str]):
        """The game's own names, types and source files, when it shipped with them; None when it didn't."""
        return None

    def debug_brief(self, known: dict) -> list[str]:
        """A function's brief lines from what debug_info (or debug_of) knew about it."""
        return []

    def debug_of(self, fp, version: str, symbol: str) -> dict | None:
        """PROJECT mode: what the game's own debug information says about a function (its symbol in the report), for
        its brief (debug_brief's lines); None: nothing (the import found none, or not about this function)."""
        return None

    def after_import(self, net, slug: str, *, chosen: bool, log=print) -> None:
        """Work a new project gets once (`chosen`: the user picked its compiler)."""

    def start_sources(self, target, name_at, name, own) -> list[tuple[str, dict]]:
        """Sources worth judging an open function with before any search, written from what its target shows: a routine
        of the console's own SDK that its games copied but no library detection names (app/sdk_sample_starts.py).
        `target`: the ROM target (code, relocs with absolute addresses); `name_at(address)`: (symbol, offset) in the
        project; `own`: the profile its saved C is judged under. [(source, profile)], the likeliest first, none for
        nearly every function."""
        return []

    def profile_probes(self, facts) -> list[dict]:
        """Per-function compiler profiles worth judging an open function's saved C under, from what its target shows
        (app/profile_probe.py: `facts` has the profile it is judged under, its instruction words, the diff, its library
        identity and the profiles its matched neighbours use): [{"toolchain", "flags", "family", "why"}], the likeliest
        first, none when nothing points anywhere. Rules that depend only on the processor's flags (a MIPS GCC's `-mfp32`,
        `-G`) are in the app; what is this console's own (which older or library compiler its games mixed in) is here."""
        return []

    def library_profiles(self, own_toolchain: str, words: list[int]) -> list[dict]:
        """The per-function profiles the platform's SDK library was built with, for a library function of a game built
        with `own_toolchain` (app/profile_drafts.py judges its drafts and saved C under them): [{"toolchain", "flags",
        "why"}], the likeliest first. `words`: the target's instructions."""
        return []

    def progress_image_spans(self, image: bytes) -> dict[str, list[tuple[int, int]]]:
        """Verified data and coprocessor code ranges keyed by progress category, at ROM offsets."""
        return {}

    sdk_assembly_sizes: tuple[int, ...] = ()

    def sdk_assembly_identity(self, code: bytes, big_endian: bool = True) -> dict | None:
        """Exact self-contained handwritten SDK bodies only; no heuristic C exclusion."""
        return None

    def sdk_relocated_assembly_identity(self, code: bytes, relocations: list[tuple[int, int, int]],
                                        machine: str) -> dict | None:
        """A console's verified SDK shape with its reference object's validated relocations, if supported."""
        return None

    def sdk_runtime_identity(self, code: bytes, relocations: list, big_endian: bool = True) -> dict | None:
        """A compiler-runtime helper (libgcc's 64-bit division) told by its body and exactly its relocations."""
        return None

    sdk_entry_stub: bool = False  # the cartridge's entry stub is SDK boot code (sdk_assembly_identity tells it by shape)
    rom_header: tuple = ()  # ((start, end, label), ...): the image's fixed layout the console reads, never the game
    # (the N64's cartridge header and IPL3): the ROM Explorer records these bytes instead of calling them unknown

    sdk_linked_sizes: tuple[int, ...] = ()

    def sdk_linked_identity(self, code: bytes, image_sha1: str) -> dict | None:
        """Exact SDK library identities bound to their linked analysis image."""
        return None

    def sdk_entry_cuts(self, image: bytes) -> tuple[int, ...]:
        """Image offsets where reviewed SDK entries start and end in this exact image: an existing project whose
        function swallowed them is split there (boundary_repairs.entry_findings), as a new import is."""
        return ()

    sdk_shape_sizes: tuple[int, int] = (0, 0)  # (smallest, largest) function size sdk_shape_identity may name

    def sdk_shape_identity(self, code: bytes, big_endian: bool = True) -> dict | None:
        """A library routine told by the structures it writes, for a build no fingerprint table has (the port asks:
        `identify(builtin=True)`; display names stay exact-match). {"name", "corpus", "evidence"} or None."""
        return None

    def sdk_without_source(self, corpora) -> bool:
        """Whether a detected library routine (`corpora`: the signature collections that name it) is from a library
        no public source builds, so neither a port nor anybody else can have its C from there: it's set aside as SDK
        code on the detection alone (app/sdk_assembly._lead), not left to agents."""
        return False

    def sdk_sample_code(self, name: str) -> bool:
        """Whether a detected routine is SDK sample code that a game builds as its own, so the port kit runs the
        game's copy (`PortKit.sdk_group` None). It is still the SDK's code: set aside like the rest of the library
        (app/sdk_assembly._lead), not left to agents."""
        return False

    def scan_sdk(self, net, proj, job=None) -> None:
        """Optional binary SDK evidence, refreshed by the shared background naming task.

        Store target-bound identities, not matches or names guessed from their spelling.
        Consoles without a public fingerprint pack use the shared local archive index.
        """

    def on_start(self, net, slug: str, log=print) -> None:
        """Work each of its projects gets when the app starts (what projects imported by older versions lack)."""

    def unanalysed(self, fp) -> str | None:
        """Code of the program that the project's import left unanalysed and a new analysis can bring in without
        importing again (what an older import of this console left out), in a few words for the project's Settings
        ("the library sections XMV, D3D (2 sections)"); None: nothing. Called when Settings shows: keep it quick."""
        return None

    def analyse_unanalysed(self, net, slug: str, log=print) -> str | None:
        """Bring in what `unanalysed` names: its functions with source files of their own, set aside or not as the
        project's scope says, every existing match, note and name kept (forkengine.reanalyse). Returns what changed,
        as a sentence; None: nothing did."""
        return None

    # PROJECT mode

    def create_project(self, root: Path, game: Path, *, compiler: str | None = None, log=print) -> dict:
        """Write the community's kind of project for the game into `root`: {"platform", "id", "title", "compiler"}.
        A console that `sets_aside` takes `scope=` too, though an import should analyse the same code whatever it is:
        the scope only decides, when the project is measured, whether what it sets aside is worked on and counted."""
        raise RomError(f"{self.name} projects can't be made from scratch")

    def game_info(self, game: Path) -> dict:
        """What the game file is: {"platform", "id", "title", "sha1"}, the sha1 of what decides which game it is."""
        raise RomError(f"{self.name} projects can't be made from scratch")

    def library_sha1(self, path: Path) -> str:
        """Hash a library file in the byte order expected by this console's public projects."""
        import hashlib

        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha1").hexdigest()

    def project_build_command(self, project, command: list[str]) -> list[str]:
        """Point a public build at an installed tool when this console knows its compiler declaration."""
        return command

    def project_build_env(self, project, env: dict[str, str]) -> dict[str, str]:
        """Extra environment for a specific project's host build."""
        return {}

    def project_tool_paths(self, project) -> list[Path]:
        """Installed tools available only to this project's build process (never the user's global PATH)."""
        paths = arch.get(self.arch).build_tool_paths
        return paths(project) if paths else []

    def build_env(self) -> dict[str, str]:
        """Extra environment for this console's project builds."""
        return {}

    def tool_args(self) -> list[str]:
        """The arguments that point the project's configure step at this computer's pinned tools."""
        return []

    def adapt_draft(self, text: str) -> str:
        """Translate machine-draft type names into this console's project headers."""
        return text

    def identity(self, path: Path) -> str | None:
        """Which game a file is (a sha1), when that isn't the file's own bytes: rooms check members have the same."""
        return None

    def release_key(self, rom: dict) -> str | None:
        """What every release (region) of one game shares and other games don't, from its imported `rom` facts,
        or None where nothing does (app/regional.py then compares the games' code)."""
        return None

    def library_candidate(self, path: Path, size: int) -> bool:
        """Whether a library file is plausible before the search hashes its contents."""
        return True

    def fork_game_help(self, target: str, sha1: str | None) -> str | None:
        """Console-specific guidance for supplying a game file to a public decomp, or None for its usual help."""
        return None

    def prepare_fork_game(self, src: Path, dest: Path, sha1: str | None, *, move: bool = False) -> bool:
        """Prepare a user's file in the format a public decomp expects; True when this console placed it."""
        return False

    def reimport(self, net, slug: str, game: Path, log=print) -> str | None:
        """A new analysis of a project the console made, from the user's copy (`game`) again, keeping every match,
        note and name (forkengine.reanalyse): Settings' Reimport. Returns what changed, as a sentence; None: nothing
        did, or the change was taken back (the project's feed says why)."""
        raise RomError(f"{self.name} projects can't be reimported yet: their own build sets their functions")

    reimports = False  # reimport is its own (Settings shows Reimport for its projects)

    def check_rebuild(self, fp, version: str, log=print) -> dict:
        """Build the project and compare what it makes with the user's copy: {"identical", "detail"}."""
        raise RomError(f"{self.name} projects aren't rebuilt and compared here")

    def read_data(self, fp, name: str, length: int) -> str | None:
        """A data symbol's bytes, when the project's objects don't hold the game's data; None: they do."""
        return None

    def target(self, fp) -> str:
        """Processor target for project compilers, or empty when all compilers apply."""
        return ""

    def project_compilers(self, fp, cfg: dict | None = None) -> list[Compiler]:
        """Compilers able to build this project's target (and, with its settings, not newer than the game)."""
        target = self.target(fp)
        return [compiler for compiler in (self.compilers_for(cfg) if cfg is not None else self.enabled_compilers())
                if not target or not compiler.target or compiler.target == target]

    def compilers_for(self, cfg: dict) -> tuple[Compiler, ...]:
        """The console's compilers a project may use: none released after the year its settings give for the game
        (`released`, set in the project's Settings). A game built in 1998 was not built with a 2009 compiler, and a
        6-instruction function that matches both says nothing about which one."""
        year = released_year(cfg)
        return tuple(c for c in self.compilers if (not year or not c.released or c.released <= year)
                     and not toolchains.is_disabled(c.id))

    def enabled_compilers(self) -> tuple[Compiler, ...]:
        """`compilers` without the ones the user disabled in Compilers & tools."""
        return tuple(c for c in self.compilers if not toolchains.is_disabled(c.id))

    def file_compiler(self, fp, source: str) -> str | None:
        """The compiler (one of `compilers`) the project builds a source file with, when its build lets each file have
        its own: then try_compiler can switch it. None: the project's build decides alone."""
        return None

    def draft_types(self, fp) -> dict | None:
        """The project's own types for its Ghidra drafts, or None: {"header": C Ghidra parses, "data": {symbol: type},
        "names": {a name drafts would write: the typed name to write instead}} (forkengine._draft)."""
        return None

    # what file_compiler and file_ranges read (globs in the project): the overview, asked every second, reads them
    # again only when one changed (forkengine._file_parts). None named: read again every time
    compiler_config: tuple[str, ...] = ()

    splits_sources = False  # split_source divides a source file in its config (else forkengine's dtk-template way)

    def rename_symbol(self, fp, version: str, old: str, new: str) -> dict:
        """Give a symbol (a function, data) a new name in the project's config, where the game's names come from
        (ForkEngine.rename_symbol does the source files and checks the rebuild). Returns each config file changed,
        with what it held before."""
        raise RomError(f"{self.name} projects can't rename the game's symbols yet: name things in comments meanwhile")

    # rename_symbol's new name is the one objdiff's report gives the function from then on (False: the report keeps
    # the original's symbol, and the real name is real_names')
    renames_in_report = True
    # an attempt that writes an unnamed function as a C++ constructor or destructor (CFoo::CFoo) gives it that real
    # name (rename_symbol), which its build pairs with the original's symbol, calls to it included
    names_structors = False
    # its symbols may name a CodeWarrior this-adjust thunk, @N@<mangled member>, which no source spells (rename_symbol)
    thunk_names = False

    def real_names(self, fp, version: str) -> dict[str, str]:
        """The report's name of a function (the original's symbol, renames_in_report False) -> the real name
        rename_symbol gave it: how its source spells it now."""
        return {}

    def generated_functions(self, fp, version: str) -> dict[str, str]:
        """The report's name of each function the project's analysis found no C of its own makes -> why (PC: Visual
        C++'s exception-handling stubs, which compiling the function they belong to makes): measuring sets them aside
        as hand-written assembly is, whatever the project covers, unless the user gave one back to the agents."""
        return {}

    def rename_pattern(self, old: str) -> str:
        """A regex for how source files spell `old`, which rename_symbol replaces with the new name."""
        return rf"\b{re.escape(old)}\b"

    def split_source(self, fp, version: str, source: str, at: str, new: str, keep: set[str] = frozenset()) -> dict:
        """Divide `source` (relative to the project) at function `at` (its symbol) in the project's config: its code
        from there on becomes `new`'s, which builds with the compiler `source` has (and its flags, where the console
        keeps them per file: `keep`, the matched functions, may decide them). Returns each config file changed, with
        what it held before (to take it back)."""
        raise RomError(f"{self.name} projects divide their source files in their own way")

    def join_functions(self, fp, first: str, last: str, keep: set[str], log=print) -> str:
        """Make one function of `first` to `last` in the project's config (agents agreed the analysis cut it:
        ForkEngine.propose_join, which checks the rebuild); returns what changed, as a sentence. Not for matched
        functions (`keep`)."""
        raise RomError(f"{self.name} projects can't join functions yet: the agents' agreement is kept for when they can")

    def function_addresses(self, fp) -> dict[tuple[str, str], int]:
        """Original addresses by (unit, symbol), where relocatable targets cannot carry them for objdiff."""
        return {}

    def function_extent(self, fp, symbol: str) -> tuple[int, int] | None:
        """(address, size) of a function by its symbol, in a project the console made: where report_boundary's `end`
        falls. None where it can't tell (a fork's functions are its project's own)."""
        return None

    def cut_function(self, fp, symbol: str, at: int, keep: set[str], why: str = "") -> str:
        """End a function at address `at` in the project's config (agents agreed it runs on past its end:
        ForkEngine.report_boundary, which checks the rebuild); the rest becomes a function of its own, set aside when
        it isn't code (`why`: what agents said it is). Returns what changed, as a sentence. Not for matched functions
        (`keep`)."""
        raise RomError(f"{self.name} projects can't cut functions yet: the agents' agreement is kept for when they can")

    def set_file_compiler(self, fp, source: str, compiler: str) -> str:
        """Make the project build a source file with `compiler` (file_compiler says whether it can); returns the file
        that says so, relative to the project (to commit)."""
        raise RomError(f"{self.name} projects set their compilers in their own build")

    def program_compilers(self, fp) -> list[tuple[str, int, str, bool]]:
        """What the game's program itself says built it, where its files each have a compiler: (one of `compilers`
        to build them with, how many of its files, in words, whether it's installed), most files first; [] where it
        doesn't say. The compiler map shows it, and its survey tries these (app/filecompilers.py)."""
        return []

    def file_flags(self, fp, source: str) -> list[str] | None:
        """The flags a source file is built with on top of the project's, where each file can have its own (PC:
        /Oy-), else None: search_flags tries their variants (flag_variants) there."""
        return None

    def set_file_flags(self, fp, source: str, flags: list[str]) -> str:
        """Build a source file with `flags` on top of the project's; returns the file that says so (to commit)."""
        raise RomError(f"{self.name} projects set their flags in their own build")

    def flag_variants(self, flags: list[str], fp=None, source: str = "", named: str = "") -> list[list[str]]:
        """A source file's flags (first) and the variants of them search_flags tries, for the file `source` of `fp`:
        `named`, the flags an agent named (checked against what the file's compiler takes; NetworkError otherwise),
        else the console's own sweep."""
        return [flags]

    def file_ranges(self, fp) -> dict[str, list[tuple[int, int]]]:
        """Where each source file's code is ({source: [(start, end)]}): the project Settings' address ranges, for a
        project whose files each have a compiler."""
        return {}

    def set_own_compiler(self, fp, compiler: str, sources: list[str]) -> list[str]:
        """Make `compiler` the project's own, every one of `sources` keeping the compiler it has; returns the files
        changed (relative to the project, to commit)."""
        raise RomError(f"{self.name} projects set their compilers in their own build")

    def data_bytes(self, fp, addr: int, length: int) -> bytes | None:
        """The raw bytes at an address of the user's copy (for diffs to show the constants an instruction loads), or
        None where the project can't tell."""
        return None

    def classes(self, fp):
        """The C++ classes the console reads from a project's program (classes.Classes, with the names agents know
        its functions by in `labels` and `symbols`), for get_class, briefs and drafts as `Class::method`; None where
        it reads none (PC: the program's run-time type information and the vtables its constructors store,
        consoles/pc/rtti.py)."""
        return None

    def structs(self, fp):
        """The struct layouts guessed from a project's code (structs.Structs, with the names agents know its
        functions by in `labels` and `symbols`), for guess_struct and briefs; None where it reads none (PC: the
        program's functions by its processor's Arch.field_accesses, consoles/pc/rtti.py)."""
        return None

    def bss_start(self, image: bytes) -> int | None:
        """Where the program's .bss starts in RAM, read from its own code (the N64's boot stub clears it), or None.
        Initialised data runs from the end of a code segment's text up to it (app/data_units.py)."""
        return None

    # for agents

    known_assembly_sizes: tuple[int, ...] = ()

    def known_assembly_name(self, code: bytes) -> str | None:
        """Descriptive name for an exact, non-SDK assembly signature."""
        return None

    def asm_reason(self, code: bytes) -> str | None:
        """Why a function's code can't come from a compiler (hand-written assembly), or None."""
        reason = arch.get(self.arch).asm_reason
        return reason(code, self.big_endian, cpu=self.cpu_variant) if reason else None

    def boundary_reason(self, code: bytes) -> str | None:
        """Advisory target-extent warning where the processor has a reader."""
        reason=arch.get(self.arch).boundary_reason
        if not reason or self.asm_reason(code):return None
        return reason(code,self.big_endian,cpu=self.cpu_variant)

    def is_padding(self, code: bytes, fn=None) -> bool:
        """Whether `code` is all this processor's alignment padding (its nop/filler), so a function trimmed
        down to it is nothing to match. The reader is chosen by the function's mode (GBA: ARM vs Thumb), so
        pass `fn`; without it the console's default mode is used. A processor with no padding reader says no."""
        pad = arch.get(self.target_arch(fn) if fn is not None else self.arch).is_padding
        return bool(pad and pad(code, self.big_endian))

    def ends_in_delay_branch(self, code: bytes, fn=None) -> bool:
        """Whether `code`'s last instruction has a delay slot, so the word after it belongs to the function
        (a delay-slot nop is not alignment padding). The reader is chosen by the function's mode; pass `fn`.
        A processor with no delay slots says no."""
        hook = arch.get(self.target_arch(fn) if fn is not None else self.arch).ends_in_delay_branch
        return bool(hook and hook(code, self.big_endian))

    def up_front_guide(self, compiler: str) -> str:
        """The guide every helper gets before its first claim: on matching `compiler`'s code ("" for none)."""
        return self.compiler_guide

    def m2c_target(self, compiler: str = "") -> str:
        """m2c's target for drafts of code `compiler` built, without the language; "" when m2c can't read it."""
        return self.m2c

    def draft_call_names(self, asm: str, name_at) -> str:
        """The assembly drafts and briefs read, with calls spelled as the draft decompiler knows them. `name_at`:
        an address -> (symbol, offset into it) in this project (GBA: libgcc's call-through-a-register thunks, and calls
        to a bare luvdis label)."""
        return asm

    # Drafts of its own, where m2c can't read the code (PC: consoles/pc/drafts.py): autopilot, the background drafter
    # and redraft use these in a game started from scratch
    own_drafts = False
    own_tools: frozenset[str] = frozenset()  # tools of ROM projects its games started from scratch have too

    def prepare_drafts(self, fp) -> str | None:
        """What its drafts need in the project (a header of the draft decompiler's types), written when it's missing:
        the path written, for a commit, or None."""
        return None

    def exact_drafts(self, fp, symbol: str, known: str = "") -> list[tuple[str, str]]:
        """C for a function of one of the tiny shapes its compiler makes from a line of C, read from its code, as
        [(prelude, definition)]: autopilot tries them first. `known`: the header and file's text."""
        return []

    def compilable_draft(self, fp, symbol: str, draft: str, known: str = "") -> tuple[str, str] | None:
        """A machine draft (Ghidra's) as C that compiles in the function's source file, (prelude, definition); None
        when it can't be."""
        return None

    def installable_compilers(self) -> list[str]:
        """Its compilers the app installs itself, one toolchain each, that can run here (ROM mode's: "install them
        all" lets the import's compiler test try every one). A project console's come in its pack (`packs`)."""
        reg = toolchains.registry()
        return [c.id for c in self.compilers if c.id in reg and reg[c.id].supported]

    def recognizes_objdiff(self, config: dict) -> bool:
        """Resolve ambiguous external platform identifiers using console-owned facts."""
        return False

    def project_facts(self) -> dict:
        """What a project's page and its line in the project list say about its console."""
        return {"platform": self.id, "platform_name": self.name, "platform_short": self.short or self.name,
                "layout": self.layout}

    def describe(self) -> dict:
        """What the GUI shows about it (the `consoles` list of /api/state)."""
        return {"id": self.id, "name": self.name, "short": self.short or self.name, "aliases": list(self.aliases),
                "status": self.status, "arch": self.arch, "mode": self.mode, "judge": self.judge, "layout": self.layout,
                "import_note": self.import_note, "import_error": self.import_error,
                "features": sorted(self.features), "packs": [*(tool for tool, _ in self.packs), *self.kits],
                "compilers": [{"id": c.id, "name": c.name, "built": c.built, "target": c.target} for c in self.compilers],
                "installable": self.installable_compilers(),
                "default_compiler": self.default_compiler({}, "") if self.mode else "",
                "sets_aside": self.mode == PROJECT and self.sets_aside,
                "import_options": [{"id": i, "label": q, "choices": [{"value": v, "text": t} for v, t in c]}
                                   for i, q, c in self.import_options] if self.mode == PROJECT else [],
                "games_in_folders": type(self).program_in is not Console.program_in}  # (a dropped file comes alone)


def _registry() -> list[Console]:
    from .gba import GBA
    from .gc_wii import GAMECUBE, WII
    from .n64 import N64
    from .nds import NDS
    from .pc import PC
    from .ps1 import PS1
    from .ps2 import PS2
    from .ps3 import PS3
    from .ps4 import PS4_CONSOLE
    from .psp import PSP
    from .public import PUBLIC_ONLY
    from .xbox import XBOX
    from .xbox360 import XBOX360

    # the order sniff is asked in: a file is the first console's that says it's its own (the PSP and the PS1 before
    # the PS2, whose sniff takes any ISO 9660 disc and any MIPS ELF; the Xbox and the Xbox 360 before them all: a
    # full disc dump starts with a DVD video partition, whose ISO 9660 filesystem is what a PlayStation sniff sees;
    # the PS3 before the PS2 too, though the PS2 takes only 32-bit MIPS ELFs)
    return [N64, XBOX360, XBOX, PSP, PS1, PS3, PS2, PS4_CONSOLE, GBA, GAMECUBE, WII, PC, NDS, *PUBLIC_ONLY]


CONSOLES: list[Console] = _registry()
_BY_ID = {key: c for c in CONSOLES for key in (c.id, *c.aliases)}


def get(platform: str | None) -> Console:
    """The console a project's platform names (old ids too); an unknown one is a console with only that name."""
    return _BY_ID.get(platform or "") or Console(id=platform or "", name=platform or "")


def of(cfg: dict) -> Console:
    """The console of a project, from its settings. ROM projects from before configs named their platform are N64
    ones."""
    return get(cfg.get("platform") or ("n64" if cfg.get("kind") == "rom" else ""))


def default_flags(cfg: dict, toolchain: str) -> list[str]:
    """A compiler's flags for a project's game: its console's, with small data as the game keeps it (small_gp)."""
    console = of(cfg)
    flags = console.default_flags(toolchain, small_gp(cfg))
    return flags + [f for f in console.game_flags(cfg, toolchain) if f not in flags]


def small_gp(cfg: dict) -> int:
    """The project's $gp when its game keeps data $gp-relative, else 0. The program's own evidence (rom.small_data,
    read_game's) wins over a $gp it merely has: every PSP module's info gives one, used or not."""
    return 0 if (cfg.get("rom") or {}).get("small_data") is False else cfg.get("gp") or 0


def name(platform: str | None) -> str:
    return get(platform).name


def startable() -> list[Console]:
    """The consoles whose games start from the user's own copy."""
    return [c for c in CONSOLES if c.mode]


def identify(file: bytes | Path) -> Console:
    """The console of the file the user picked (bytes, or a file on disk read in place: discs are gigabytes)."""
    if isinstance(file, (str, Path)):
        with open(file, "rb") as f:
            head = f.read(HEAD_BYTES)
        file = Path(file)
    else:
        head = bytes(file[:HEAD_BYTES])
    for console in startable():
        if console.sniff(head, file):
            return console
    supported = ", ".join(f"{c.name} ({c.layout})" for c in startable())
    raise RomError(f"this isn't a game file decompdecomp can start from scratch: it reads {supported}. For other "
                   "consoles, continue a public decomp")


def game_in(folder: Path) -> Path:
    """The game's file in a folder the user pointed at (Console.program_in), or a RomError saying there's none."""
    found = next((path for console in startable() if (path := console.program_in(folder)) is not None), None)
    if found is None:
        raise RomError(f"{folder} holds no game file decompdecomp starts from a folder (a Windows game's .exe): "
                       "pick the game's file itself")
    return found


def compiler(compiler_id: str) -> tuple[Console, Compiler] | None:
    """The console a compiler belongs to, and its entry there."""
    return next(((c, k) for c in CONSOLES for k in c.compilers if k.id == compiler_id), None)


def released_year(cfg: dict) -> int:
    """The year a project's game came out (its `released` setting), 0 when it hasn't been given."""
    try:
        return max(0, int(cfg.get("released") or 0))
    except (TypeError, ValueError):
        return 0


def too_new(cfg: dict, compiler_id: str) -> str:
    """Why a project may not use a compiler (released after its game), or "" when it may."""
    year, found = released_year(cfg), compiler(compiler_id)
    if year and found and found[1].released > year:
        return (f"{found[1].name} came out in {found[1].released}, after this game ({year}), so the game was not built "
                "with it. Change the game's release year in its compiler settings if that is wrong.")
    return ""


def compiler_name(compiler_id: str) -> str:
    """A compiler's short name, from the console that lists it (its toolchain's name otherwise)."""
    found = compiler(compiler_id)
    if found:
        return found[1].name
    try:
        return toolchains.get(compiler_id).name
    except (KeyError, toolchains.ToolchainError):
        return compiler_id


def guide_dirs() -> list[Path]:
    """Where guides for agents are: each console's guides/ folder."""
    here = Path(__file__).parent
    return sorted(p for p in here.glob("*/guides") if p.is_dir())
