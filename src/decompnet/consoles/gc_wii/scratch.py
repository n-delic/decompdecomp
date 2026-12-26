"""Start a GameCube or Wii decompilation from scratch: a dtk-template project made for the user's own game.

dtk-template is the community's standard project layout (CC0). decomp-toolkit analyses the game's program, finds
every function and splits the program into objects; the project then rebuilds the program byte for byte (checked
against its SHA-1) on every build, with decompiled source linked in as units match. That makes the result the base
for ports and mods from the first minute, and the same kind of project as the GameCube and Wii decomps on
decomp.dev, so it can be shared and continued anywhere.

The game's REL modules (code loaded at run time: Mario Party's boards and minigames are 99 of them) are analysed
with it, as the community's projects do: often most of a game's functions are in them.

Each code region dtk finds gets a source file (src/auto/text_<address>.c; a module's in src/auto/<module>/) for
agents to write into; decompdecomp's
fork engine then works on it like on any community project. Tools are decompdecomp's pinned copies (dtk, binutils,
CodeWarrior via wibo, objdiff, sjiswrap), so the build is offline and checksum-verified.

dtk-template builds each Object(...) in configure.py with its library's mw_version, unless the Object names one:
these helpers write Object(NonMatching, "game/x.c", mw_version="GC/1.2.5") for a source file that needs a version
of its own, which try_compiler and Settings switch (issue #26: a file whose functions matched only with GC/1.2.5 in
a project built with GC/1.3.2).
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from decompnet.hostenv import NO_WINDOW

from ... import toolchains
from ...forks import dtksplits
from ...forks.project import ForkError, ForkProject, mark_ninja_stale, write_whole
from ...limits import capped
from . import GAMECUBE, WII

GC_DEFAULT, WII_DEFAULT = GAMECUBE.usual, WII.usual
REL_EMPTY = "REL/empty.c"
DISC_MAGIC = {b"RVZ\x01": "rvz", b"WIA\x01": "wia", b"WBFS": "wbfs", b"CISO": "ciso"}
GCZ_MAGIC = 0xB10BC001
# a PSP .cso starts with CISO too, then its header's own size (0x18, or 0 from older tools) where a GameCube or Wii
# CISO has its block size (2 MiB by default): not a disc dtk reads
PSP_CISO_HEADER_SIZES = (0, 0x18)
# a disc's header (boot.bin): a magic word says which console's disc it is
GC_DISC_MAGIC, GC_MAGIC_AT = 0xC2339F3D, 0x1C
WII_DISC_MAGIC, WII_MAGIC_AT = 0x5D1C9EA3, 0x18
DISC_HEAD_BYTES = 0x440  # the header: game ID, title and both magics
GAME_ID_CHARS = 6  # GP6E01: game, region, maker
TITLE_START, TITLE_END = 0x20, 0x400
# a program (DOL): 7 text and 11 data sections, as three tables of 18 words (file offsets, addresses, sizes)
DOL_SECTIONS = 18
DOL_TEXT_SECTIONS = 7  # the first of them; the rest are data
DOL_TABLE_BYTES = DOL_SECTIONS * 4
DOL_OFFSETS_AT, DOL_ADDRESSES_AT, DOL_SIZES_AT = 0, DOL_TABLE_BYTES, 2 * DOL_TABLE_BYTES
DOL_ENTRY_AT = 0xE0
DOL_HEADER_BYTES = 0x100
DOL_WHOLE_BYTES = 64 << 20  # a file smaller than this is read whole to check it's a DOL, else only its header
RAM_START, RAM_END = 0x80000000, 0x81800000  # the GameCube's 24 MB (the Wii's MEM1): where programs are loaded
# a REL module's header
REL_HEADER_BYTES = 0x40
REL_MAX_SECTIONS = 32
REL_VERSIONS = (1, 3)  # the oldest and newest
REL_MAX_MODULE_ID = 0x10000
REL_VERSION_AT, REL_IMPORTS_AT = 0x1C, 0x28
REL_IMPORT_BYTES = 8  # each import: a module id and where its relocations are
EXTAB_ENTRY_BYTES = 12  # extabindex: (function, size, its extab entry)
MAX_FUNCTION_BYTES = 0x100000  # an exception table's size bigger than this is not a function's
VFS_BATCH = 64  # files copied out of a disc per dtk call
DTK_SECONDS, COPY_SECONDS, BUILD_SECONDS = 600, 1800, 3600
ERROR_TAIL = 300  # how much of a tool's message an error shows
REPAIRS_MAX = 40  # repairs of dtk's split, one at a time, before giving up
_GAME_ID = re.compile(f"[A-Z0-9]{{{GAME_ID_CHARS}}}")


def comment_version(compiler: str) -> int:
    """The `.comment` version dtk writes into split objects, from the CodeWarrior version."""
    if compiler.startswith("Wii"):
        return 14
    m = re.match(r"GC/(\d+)\.(\d+)", compiler)
    major, minor = (int(m.group(1)), int(m.group(2))) if m else (1, 3)
    if major >= 3:
        return 14
    if (major, minor) >= (2, 7):
        return 11
    if (major, minor) >= (1, 3) and "1.3" != compiler[3:]:
        return 10
    return 8


# When CodeWarrior's linker can't link the game's objects (Twilight Princess's modules with the GC 1.3.2 linker:
# "internal linker error"), or links them into other bytes than the game's (TP with 2.6), the game was built with a
# newer one: these are tried in order (TP: 2.7, as its decomp uses).
NEWER_LINKERS = {"GC": ["GC/1.3.2", "GC/2.6", "GC/2.7", "GC/3.0a5"], "Wii": ["Wii/1.0", "Wii/1.1", "Wii/1.3", "Wii/1.7"]}


def _next_linker(compiler: str, log_tail: str) -> str | None:
    """The next newer CodeWarrior linker to try after a link failure, or None."""
    crashed = "internal linker error" in log_tail  # (an undefined symbol is a different problem)
    differs = re.search(r"\.(dol|rel): \S*FAILED", log_tail) is not None  # links, but not into the game's bytes
    if not (crashed or differs):
        return None
    family = NEWER_LINKERS.get(compiler.split("/", 1)[0], [])
    later = family[family.index(compiler) + 1:] if compiler in family else []
    base = Path(toolchains.path("mwcc"))
    return next((v for v in later if (base / v / "mwldeppc.exe").exists()), None)


def _use_linker(root: Path, game_id: str, compiler: str, sources: list[str], rels: bool) -> None:
    cfg = root / "config" / game_id / "config.yml"
    cfg.write_text(re.sub(r"^mw_comment_version: \d+$", f"mw_comment_version: {comment_version(compiler)}",
                          cfg.read_text(encoding="utf-8"), count=1, flags=re.M), encoding="utf-8")
    _write_configure(root, game_id, compiler, sources, rels)


def is_dol(data: bytes) -> bool:
    """A GameCube/Wii program (DOL): 7 text + 11 data section offsets, addresses in 0x80000000-0x81800000."""
    if len(data) < DOL_HEADER_BYTES:
        return False
    offs, addrs, sizes = _dol_tables(data)
    entry = struct.unpack_from(">I", data, DOL_ENTRY_AT)[0]
    used = [(offset, address, size) for offset, address, size in zip(offs, addrs, sizes) if size]
    if not used or not RAM_START <= entry < RAM_END:
        return False
    return all(DOL_HEADER_BYTES <= offset and offset + size <= len(data) and RAM_START <= address < RAM_END
               for offset, address, size in used)


def _dol_tables(dol: bytes) -> tuple[tuple[int, ...], ...]:
    """A DOL's sections: (file offsets, addresses, sizes), 18 each."""
    return tuple(struct.unpack_from(f">{DOL_SECTIONS}I", dol, at)
                 for at in (DOL_OFFSETS_AT, DOL_ADDRESSES_AT, DOL_SIZES_AT))


def disc_kind(head: bytes) -> str | None:
    """GameCube/Wii disc image formats dtk reads (ISO/GCM by magic, compressed formats by their headers)."""
    if len(head) >= GC_MAGIC_AT + 4 and struct.unpack_from(">I", head, GC_MAGIC_AT)[0] == GC_DISC_MAGIC:
        return "gc"
    if len(head) >= WII_MAGIC_AT + 4 and struct.unpack_from(">I", head, WII_MAGIC_AT)[0] == WII_DISC_MAGIC:
        return "wii"
    psp_ciso = head[:4] == b"CISO" and len(head) >= 8 and struct.unpack_from("<I", head, 4)[0] in PSP_CISO_HEADER_SIZES
    if (head[:4] in DISC_MAGIC and not psp_ciso) or (len(head) >= 4 and struct.unpack("<I", head[:4])[0] == GCZ_MAGIC):
        return "packed"
    return None


def _dtk() -> str:
    toolchains.ensure("dtk", log=lambda *_: None)
    return str(toolchains.binary("dtk"))


def _vfs_read(disc: Path, inner: str) -> bytes:
    with tempfile.TemporaryDirectory(prefix="decompwtf-disc-") as tmp:
        out = Path(tmp) / Path(inner).name
        res = subprocess.run(capped([_dtk(), "vfs", "cp", f"{disc}:{inner}", str(out)]), capture_output=True, text=True,
                             timeout=DTK_SECONDS, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        if res.returncode != 0 or not out.exists():
            why = (res.stderr or res.stdout).strip()[-ERROR_TAIL:]
            raise ForkError(f"couldn't read {inner} from the disc image: {why}")
        return out.read_bytes()


def disc_id(path: Path) -> str | None:
    """The game ID (e.g. GP6E01) of a GameCube/Wii disc image in any format dtk reads, or None if it isn't one."""
    try:
        with open(path, "rb") as f:
            head = f.read(DISC_HEAD_BYTES)
        kind = disc_kind(head)
        if kind is None:
            return None
        boot = head if kind in ("gc", "wii") else _vfs_read(path, "sys/boot.bin")
    except (OSError, ForkError):
        return None
    gid = boot[:GAME_ID_CHARS].decode("ascii", "replace")
    return gid if _GAME_ID.fullmatch(gid) else None


def vfs_copy(disc: Path, inner: list[str], dest: Path) -> None:
    """Copy files (paths inside the disc, like files/dll/m699Dll.rel) out of a disc image into `dest`."""
    dest.mkdir(parents=True, exist_ok=True)
    for at in range(0, len(inner), VFS_BATCH):
        batch = [f"{disc}:{name}" for name in inner[at:at + VFS_BATCH]]
        res = subprocess.run(capped([_dtk(), "vfs", "cp", "-q", *batch, f"{dest}{os.sep}"]),
                             capture_output=True, text=True, timeout=COPY_SECONDS, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        if res.returncode != 0:
            why = (res.stderr or res.stdout).strip()[-ERROR_TAIL:]
            raise ForkError(f"couldn't copy files out of the disc image: {why}")


def vfs_list(disc: Path) -> list[str]:
    """Every file in a disc image (paths like files/dll/m302Dll.rel)."""
    res = subprocess.run(capped([_dtk(), "vfs", "ls", "-r", "-s", f"{disc}:"]), capture_output=True, text=True,
                         timeout=DTK_SECONDS, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if res.returncode != 0:
        raise ForkError(f"couldn't list the disc image's files: {(res.stderr or res.stdout).strip()[-ERROR_TAIL:]}")
    return [line.strip() for line in res.stdout.splitlines() if line.strip() and not line.strip().endswith("/")]


def is_rel(data: bytes) -> bool:
    """A REL module: a small module id, up to 32 sections whose table follows the 0x40-byte header (version 1-3)."""
    if len(data) < REL_HEADER_BYTES:
        return False
    module_id, _, _, sections, table = struct.unpack_from(">IIIII", data)
    version = struct.unpack_from(">I", data, REL_VERSION_AT)[0]
    oldest, newest = REL_VERSIONS
    return (0 < module_id < REL_MAX_MODULE_ID and 0 < sections <= REL_MAX_SECTIONS
            and REL_HEADER_BYTES <= table < len(data) and oldest <= version <= newest)


def rel_imports(data: bytes) -> set[int]:
    """The ids of the modules a REL module refers to (its import table; 0 is the program)."""
    if len(data) < REL_IMPORTS_AT + REL_IMPORT_BYTES:
        return set()
    table, size = struct.unpack_from(">II", data, REL_IMPORTS_AT)
    end = min(table + size, len(data) - REL_IMPORT_BYTES + 1)
    return {struct.unpack_from(">I", data, at)[0] for at in range(table, end, REL_IMPORT_BYTES)}


def is_compressed_rel(data: bytes) -> bool:
    """A REL module packed with Sega's SaCompGC (Sonic Adventure DX keeps some of its modules so): the marker sits
    near the start of the file. decompdecomp can't unpack those yet."""
    return b"SaCompGC" in data[:REL_HEADER_BYTES] or b"SACompGC" in data[:REL_HEADER_BYTES]


def disc_modules(disc: Path, packed: list[str] | None = None) -> list[tuple[str, str, str, int]]:
    """The REL modules on a disc: (name, path in the disc, sha1, module id), in the disc's order. Modules can also
    be packed in an archive (Twilight Princess keeps 134 of its 250 in files/RELS.arc): dtk reads those by the
    path "files/RELS.arc:mmem/d_a_bg.rel". Archives are looked into when their name says they hold RELs.
    `packed`: gets the paths of modules compressed in a way decompdecomp can't read (see is_compressed_rel)."""
    files = vfs_list(disc)
    rels = [f for f in files if f.lower().endswith(".rel")]
    for arc in (f for f in files if re.search(r"rel", Path(f).name, re.I) and Path(f).suffix.lower() in (".arc", ".szs", ".carc")):
        try:
            rels += [f"{arc}:{inner}" for inner in vfs_list(Path(f"{disc}:{arc}")) if inner.lower().endswith(".rel")]
        except ForkError:
            continue
    if not rels:
        return []
    out, names = [], set()
    unique = len({Path(r).name for r in rels}) == len(rels)
    with tempfile.TemporaryDirectory(prefix="decompwtf-rels-") as tmp:
        if unique:  # all at once; else one folder each (two modules may share a file name in different folders)
            vfs_copy(disc, rels, Path(tmp) / "all")
        for i, rel in enumerate(rels):
            if not unique:
                vfs_copy(disc, [rel], Path(tmp) / str(i))
            data = (Path(tmp) / ("all" if unique else str(i)) / Path(rel).name).read_bytes()
            if not is_rel(data):
                if packed is not None and is_compressed_rel(data):
                    packed.append(rel)
                continue
            name = re.sub(r"[^A-Za-z0-9_]", "_", Path(rel).stem) or f"module{i}"
            while name in names:
                name += "_"
            names.add(name)
            out.append((name, rel, hashlib.sha1(data).hexdigest(), struct.unpack(">I", data[:4])[0]))
    return out


def game_info(path: Path) -> dict:
    """What the user dropped: {"platform": gc|wii, "id", "title", "kind": dol|disc, "dol": bytes}."""
    with open(path, "rb") as f:
        head = f.read(DISC_HEAD_BYTES)
    if is_dol(path.read_bytes() if path.stat().st_size < DOL_WHOLE_BYTES else head):
        dol = path.read_bytes()
        stem = re.sub(r"[^A-Z0-9]", "", path.stem.upper())[:GAME_ID_CHARS]
        game_id = stem if len(stem) >= 4 and stem != "MAIN" else "G" + hashlib.sha1(dol).hexdigest()[:5].upper()
        return {"platform": "gc", "id": game_id, "title": path.stem, "kind": "dol", "dol": dol}
    kind = disc_kind(head)
    if kind is None:
        raise ForkError("this isn't a GameCube or Wii disc image or program (DOL)")
    boot = head if kind in ("gc", "wii") else _vfs_read(path, "sys/boot.bin")
    platform = "wii" if struct.unpack_from(">I", boot, WII_MAGIC_AT)[0] == WII_DISC_MAGIC else "gc"
    game_id = boot[:GAME_ID_CHARS].decode("ascii", "replace")
    if not _GAME_ID.fullmatch(game_id):
        raise ForkError("the disc header has no valid game ID")
    title = boot[TITLE_START:TITLE_END].split(b"\0", 1)[0].decode("ascii", "replace").strip() or game_id
    return {"platform": platform, "id": game_id, "title": title, "kind": "disc", "dol": _vfs_read(path, "sys/main.dol")}


def tool_args() -> list[str]:
    """configure.py arguments pointing at decompdecomp's pinned tools."""
    for tid in ("dtk", "gc-wii-binutils", "objdiff-cli", "sjiswrap", "wibo"):
        if tid != "wibo" or (os.name != "nt" and toolchains.get("wibo").supported):
            toolchains.ensure(tid, log=lambda *_: None)
    if toolchains.installed("mwcc") is None:
        raise ForkError("GameCube and Wii games are built with CodeWarrior, which is proprietary: install it in Setup "
                        "(Metrowerks CodeWarrior) if you accept that, then try again")
    root = toolchains.root()
    plain = toolchains.spaceless(root)  # dtk-template's build.ninja runs these paths unquoted

    def at(tool: Path) -> str:
        return str(plain / tool.relative_to(root))

    args = ["--dtk", at(toolchains.binary("dtk")), "--binutils", at(toolchains.path("gc-wii-binutils")),
            "--compilers", at(toolchains.path("mwcc")), "--objdiff", at(toolchains.binary("objdiff-cli")),
            "--sjiswrap", at(toolchains.binary("sjiswrap"))]
    if toolchains.get("wibo").supported and os.name != "nt":  # configure.py has --wrapper only off Windows
        args += ["--wrapper", at(toolchains.binary("wibo"))]
    return args


TYPES_H = """/* Basic types for this decompilation (CodeWarrior conventions). Agents add structs and prototypes here or in
 * new headers next to it. */
#ifndef COMMON_H
#define COMMON_H

typedef signed char s8;
typedef unsigned char u8;
typedef signed short s16;
typedef unsigned short u16;
typedef signed long s32;
typedef unsigned long u32;
typedef signed long long s64;
typedef unsigned long long u64;
typedef float f32;
typedef double f64;
typedef int BOOL;
#define TRUE 1
#define FALSE 0
#ifndef NULL
#define NULL ((void*)0)
#endif

#endif
"""


def _libs_block(compiler: str, sources: list[str], rels: bool = False) -> str:
    """The program's source files, and the REL modules' (auto/<module>/...: compiled without small data, as RELs
    are, since a module can't reach the program's small data sections)."""
    def lib(name: str, cflags: str, files: list[str]) -> str:
        objects = "".join(f'            Object({"Matching" if s == REL_EMPTY else "NonMatching"}, "{s}"),\n' for s in files)
        return f'''    {{
        "lib": "{name}",
        "mw_version": config.linker_version,
        "cflags": {cflags},
        "progress_category": "game",
        "objects": [
{objects}        ],
    }},
'''
    main = [s for s in sources if s.count("/") == 1]
    modules = ([REL_EMPTY] if rels else []) + [s for s in sources if s.count("/") > 1]
    return "config.libs = [\n" + lib("game", "cflags_base", main) + (lib("modules", "cflags_rel", modules) if modules else "") + "]\n\n\n"


def _write_configure(root: Path, game_id: str, compiler: str, sources: list[str], rels: bool = False) -> None:
    p = root / "configure.py"
    s = p.read_text(encoding="utf-8")
    s = re.sub(r'VERSIONS = \[\n.*?\n\]', f'VERSIONS = [\n    "{game_id}",  # 0\n]', s, count=1, flags=re.S)
    s = re.sub(r'^config\.linker_version = ".*"$', f'config.linker_version = "{compiler}"', s, count=1, flags=re.M)
    if "config.shift_jis = False" not in s:  # sources are plain C (turn it back on for Japanese string literals)
        s = s.replace(f'config.linker_version = "{compiler}"', f'config.linker_version = "{compiler}"\nconfig.shift_jis = False', 1)
    if rels and "config.rel_empty_file" not in s:  # what an empty module is linked from (marked Matching)
        s = s.replace("config.shift_jis = False", f'config.shift_jis = False\nconfig.rel_empty_file = "{REL_EMPTY}"', 1)
        (root / "src" / REL_EMPTY).parent.mkdir(parents=True, exist_ok=True)
        (root / "src" / REL_EMPTY).write_text("", encoding="utf-8")
    start = s.index("config.libs = [")
    end = s.index("# Optional callback to adjust link order")
    p.write_text(s[:start] + _libs_block(compiler, sources, rels) + s[end:], encoding="utf-8")


# ------------------------------------------------------------------ each source file's compiler (issue #26)

# dtk-template builds every Object(...) with its library's mw_version ("mw_version": config.linker_version in what
# _libs_block writes), unless the Object names one: Object(NonMatching, "game/x.c", mw_version="GC/1.2.5") builds
# that file with another CodeWarrior. One file needing another version than the project's is what an agent found on a
# GameCube game (issue #26: its code matched 100% with GC/1.2.5 while the project built everything with GC/1.3.2).
_LINKER_VERSION = re.compile(r'^config\.linker_version\s*=\s*"([^"]*)"', re.M)
_MW_VERSION = re.compile(r'\bmw_version\s*=\s*(["\'])(.*?)\1')
_OWN_LINE = re.compile(r'\r?\n[ \t]*mw_version\s*=\s*(["\']).*?\1,?')  # a keyword option with a line to itself


def _read(path: Path) -> str:
    """A project file as it is on disk, its line endings kept too (a project made on Windows has CRLF)."""
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def _write(path: Path, text: str) -> None:
    """Write a project file in one step: a build reading it meanwhile sees the old text or the new one, never half."""
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    tmp.replace(path)
    if path.name == "configure.py":
        mark_ninja_stale(path.parent, path)


def configured_compiler(root: Path) -> str | None:
    """The project's own CodeWarrior version: configure.py's config.linker_version, what each of its libraries builds
    with (None: configure.py doesn't say)."""
    try:
        found = _LINKER_VERSION.search(_read(root / "configure.py"))
    except OSError:
        return None
    return found.group(1) if found else None


def _configure(root: Path) -> str:
    """configure.py's text, for a change that must write it: a project without one is not set up."""
    try:
        return _read(root / "configure.py")
    except OSError:
        raise ForkError("configure.py isn't there: this project's build setup is missing (set the project up again)") from None


def object_name(source_dir: str, source: str) -> str:
    """A source file as configure.py's Object(...) names it: `source` is relative to the project, as objdiff.json
    names it, and configure.py's paths start at config.src_dir."""
    prefix = source_dir.strip("/") + "/"
    return source[len(prefix):] if source.startswith(prefix) else source


def _entry(text: str, name: str) -> tuple[int, int] | None:
    """Where the Object(...) entry that builds `name` (a path relative to the source directory) starts and ends."""
    for lib in dtksplits.libs(text):
        for path, start, end in lib.objects:
            if path == name:
                return start, end
    return None


@functools.lru_cache(maxsize=4)
def _versions(text: str) -> dict[str, str]:
    """{Object path: the mw_version it names ("" when it names none)} in configure.py's `text`, read once per version
    of the file: the app asks for each source file's compiler when it measures a project, and a big game's configure.py
    has thousands of entries. The text is the cache's key, so an edited file is read anew."""
    out = {}
    for lib in dtksplits.libs(text):
        for path, start, end in lib.objects:
            found = _MW_VERSION.search(text[start:end])
            out[path] = found.group(2) if found else ""
    return out


def object_compiler(root: Path, source_dir: str, source: str) -> str | None:
    """The CodeWarrior version a source file's Object(...) names for itself; None: it builds with the project's own
    (and a file configure.py doesn't list has none either)."""
    try:
        text = _read(root / "configure.py")
    except OSError:
        return None
    return _versions(text).get(object_name(source_dir, source)) or None


def _with_compiler(entry: str, compiler: str | None) -> str:
    """An Object(...) entry, on one line or over several, with `compiler` as its mw_version (None: without one).
    Everything else it names (extra_cflags, its status, its path) stays as it was."""
    found = _MW_VERSION.search(entry)
    if compiler is None:
        if not found:
            return entry
        if _OWN_LINE.search(entry):  # the keyword has a line of its own: the line goes with it
            return _OWN_LINE.sub("", entry, count=1)
        return re.sub(r',\s*mw_version\s*=\s*(["\']).*?\1', "", entry, count=1)  # mid-line: the comma before it too
    if found:  # replace it, never add a second
        return entry[:found.start()] + f'mw_version="{compiler}"' + entry[found.end():]
    close = entry.rfind(")")
    end = re.search(r"\r?\n([ \t]*)\)\s*$", entry) if "\n" in entry[:close] else None
    if end is None:  # the call's last argument is on the line its closing parenthesis is on
        head = entry[:close].rstrip()
        return head + (" " if head.endswith(",") else ", ") + f'mw_version="{compiler}"' + entry[close:]
    first = re.match(r"Object\(\r?\n([ \t]*)", entry)
    newline = "\r\n" if entry[end.start():].startswith("\r\n") else "\n"
    head = entry[:end.start()].rstrip()
    if not head.endswith(","):
        head += ","
    indent = first.group(1) if first else end.group(1) + "    "
    return head + newline + indent + f'mw_version="{compiler}",' + entry[end.start():]


def set_file_compiler(root: Path, source_dir: str, source: str, compiler: str, own: str) -> None:
    """Make configure.py build `source` with `compiler`, in one atomic write; the project's own (`own`) needs no
    keyword, since every library of a project decompdecomp made builds with config.linker_version."""
    path = root / "configure.py"
    text = _configure(root)
    span = _entry(text, object_name(source_dir, source))
    if span is None:
        raise ForkError(f"{source} isn't one of the project's source files: configure.py doesn't build it")
    entry = _with_compiler(text[span[0]:span[1]], None if compiler == own else compiler)
    _write(path, text[:span[0]] + entry + text[span[1]:])


def set_own_compiler(root: Path, source_dir: str, compiler: str, own: str, sources: list[str]) -> None:
    """Make `compiler` configure.py's config.linker_version, each of `sources` keeping the version it had: its Object
    names that version when it differs from the new own, and loses the keyword when it is the new own. A source
    configure.py doesn't list is left alone."""
    path = root / "configure.py"
    text = _configure(root)
    spans = sorted({span for source in sources if (span := _entry(text, object_name(source_dir, source)))}, reverse=True)
    for start, end in spans:  # back to front: an edit doesn't move the entries before it
        entry = text[start:end]
        found = _MW_VERSION.search(entry)
        version = found.group(2) if found else own
        text = text[:start] + _with_compiler(entry, None if version == compiler else version) + text[end:]
    _write(path, _LINKER_VERSION.sub(f'config.linker_version = "{compiler}"', text, count=1))


def file_ranges(root: Path, version: str, source_dir: str) -> dict[str, list[tuple[int, int]]]:
    """{source file (relative to the project): [(start, end)]} of its .text (or .textN), from the splits.txt of the
    program and of every module (Settings switches the files whose code is in an address range). A module's addresses
    are offsets in the module, as its splits.txt has them."""
    out: dict[str, list[tuple[int, int]]] = {}
    prefix = source_dir.strip("/") + "/"
    for path in sorted((root / "config" / version).rglob("splits.txt")):
        for f in dtksplits.Splits.parse(_read(path)).files:
            for sec, rng in f.sections.items():
                if re.fullmatch(r"\.text\d*", sec):
                    out.setdefault(prefix + f.name, []).append(rng)
    return out


_LIBRARY_LINE = re.compile(r"^(\S+) = \.?(\S+):0x([0-9A-Fa-f]+); // type:function\b(.*)")


def library_functions(root: Path, version: str, imported: set[str] | None = None) -> list[tuple[list[str], str]]:
    """The project's functions decomp-toolkit named from its signatures (dtklib), as (its names, the reason). They come
    from the symbols.txt files its split wrote, the program's and every module's (a module often links its own copy of
    the library, so a name can name a function in several of them): a function whose name the table has is library
    code, which the game's authors didn't write. `main`, `__init_user`, `OSReport` and `OSPanic` are not in the
    table: signatures name them, but they are often the game's own. `imported`: only these names count, the ones
    dtk wrote at the import (imported_functions), so that a name an agent gave since isn't taken for dtk's.

    A file-local function is listed under both names its object can give it: dtk adds the address to a local that
    another object refers to (`stateBusy_8023FC14`; in a module, `stateBusy_<module id>_text_1A0`) and leaves the
    others as they are, and which is which changes as files are split."""
    from . import dtklib

    config = root / "config" / version
    try:
        built = json.loads((root / "build" / version / "config.json").read_text(encoding="utf-8"))
        ids = {m["name"]: m["module_id"] for m in built.get("modules") or []}
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        ids = {}  # (not built here yet, or a file dtk didn't write: a module's locals keep their bare names only)
    out = []
    for path in sorted(config.rglob("symbols.txt")):
        for m in filter(None, map(_LIBRARY_LINE.match, _read(path).splitlines())):
            name, section, address = m.group(1), m.group(2), int(m.group(3), 16)
            if name not in dtklib.SIGNATURES or (imported is not None and name not in imported):
                continue
            names = [name]
            if re.search(r"\bscope:local\b", m.group(4)):
                if path.parent == config:
                    names.append(f"{name}_{address:08X}")
                elif path.parent.name in ids:
                    names.append(f"{name}_{ids[path.parent.name]}_{section}_{address:X}")
            out.append((names, f"library code: {name} ({dtklib.SIGNATURES[name]}), {dtklib.DTK_WHY}"))
    return out


def imported_functions(fp: ForkProject, version: str) -> set[str] | None:
    """The function names of the symbols.txt files as the import wrote them: the project's first commit (create
    commits the project as dtk's split left it). None when they can't be read (no git, or a git error)."""
    ok, roots = fp.git("rev-list", "--max-parents=0", "HEAD")
    if not ok or not roots:
        return None
    first = roots.split()[-1]  # (the oldest, should a project's history have joined another's)
    ok, files = fp.git("ls-tree", "-r", "--name-only", first, "--", f"config/{version}")
    if not ok:
        return None
    names = set()
    for path in files.splitlines():
        if path.endswith("symbols.txt"):
            ok, text = fp.git("show", f"{first}:{path}")
            if not ok:
                return None
            names.update(m.group(1) for m in map(_LIBRARY_LINE.match, text.splitlines()) if m)
    return names


def set_aside_library_functions(root: Path, version: str, imported: set[str] | None = None) -> int:
    """Write config/<version>/set_aside.json with the functions of `library_functions` (of `imported` only, when
    given), the entries the user wrote kept and this module's own replaced (DTK_WHY ends them). Returns how many
    functions it set aside that weren't. The file is nothing the project's build reads, so the rebuild stays as it
    was; forkengine._set_aside reads it as symbol -> reason, the form a dtk project has (it has no functions.json,
    whose names the file's address forms need)."""
    from . import dtklib

    found = library_functions(root, version, imported)
    ours = {name: why for names, why in found for name in names}
    listed = root / "config" / version / "set_aside.json"
    try:
        was = json.loads(listed.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        was = {}
    if not isinstance(was, dict):  # (the user's file to keep: anything but a mapping is replaced)
        was = {}
    theirs = {k: why for k, why in was.items()
              if not (isinstance(why, str) and why.endswith(dtklib.DTK_WHY))}
    now = dict(sorted({**ours, **theirs}.items()))
    if now != was:
        write_whole(listed, json.dumps(now, indent=1))
    return sum(any(name not in was for name in names) for names, _ in found)


def _build(fp: ForkProject, log) -> tuple[bool, str]:
    ok, tail = fp.run([sys.executable, "configure.py", *tool_args()], log=log)
    if not ok:
        return False, tail
    return fp.run(["ninja"], log=log, timeout=BUILD_SECONDS)


_SECTION_LINE = re.compile(r"^\t(\S+)(\s+type:\w+.*)$")


def _unique_sections(root: Path, game_id: str) -> list[str]:
    """dtk names the program's sections from their kind and order. A game whose linker script added a section of its
    own (Mario Kart: Double Dash!! keeps archives in a .BINARY section before .rodata) gets two of one name, which dtk
    writes into splits.txt and then refuses to read back ("Multiple sections with name .rodata"). Keep the usual name
    on the last of them, where the standard layout has it, give the others names of their own, and let dtk analyse
    the program again with those names (its symbols name sections too, so they start over). Returns the new names."""
    renamed = []
    for path in [root / "config" / game_id / "splits.txt", *sorted((root / "config" / game_id / "rels").glob("*/splits.txt"))]:
        renamed += _unique_in(path)
    return renamed


# CodeWarrior's REL modules keep their sections at fixed indices; dtk calls one it can't place ".section<i>"
REL_SECTIONS = {1: (".text", "code"), 2: (".ctors", "rodata"), 3: (".dtors", "rodata"), 4: (".rodata", "rodata"),
                5: (".data", "data"), 6: (".bss", "bss")}


def _standard_module_sections(root: Path, game_id: str) -> list[str]:
    """A module section dtk couldn't name (Mario Party 4's nisDll: 16 bytes of constants as ".section4", type data)
    is left out of the rebuilt module. Give it CodeWarrior's name for its index, when that name isn't taken, and let
    dtk analyse the module again. Returns the names given."""
    named = []
    for path in sorted((root / "config" / game_id / "rels").glob("*/splits.txt")):
        lines, names = _splits_sections(path)
        if not lines:
            continue
        changed = False
        for i, name in enumerate(names):
            k = re.fullmatch(r"\.section(\d+)", name or "")
            standard = REL_SECTIONS.get(int(k.group(1))) if k else None
            if standard and standard[0] not in names:
                align = re.search(r"align:\d+", lines[i])
                lines[i] = f"\t{standard[0]:<11} type:{standard[1]}" + (f" {align.group(0)}" if align else "")
                names[i] = standard[0]
                named.append(f"{path.parent.name} {standard[0]}")
                changed = True
        if changed:
            path.write_text("Sections:\n" + "\n".join(lines) + "\n", encoding="utf-8")
            (path.parent / "symbols.txt").unlink(missing_ok=True)
    return named


def _splits_sections(path: Path) -> tuple[list[str], list[str | None]]:
    """The section lines and their names from a splits.txt `Sections:` block, in index order."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return [], []
    m = re.search(r"^Sections:\n((?:\t.*\n?)+)", text, re.M)
    if not m:
        return [], []
    lines = m.group(1).rstrip("\n").split("\n")
    names = [(_SECTION_LINE.match(line) or [None, None])[1] for line in lines]
    return lines, names


def _splits_section(root: Path, game_id: str, index: int) -> str | None:
    """The section name at `index` in `splits.txt`, when present (#316: dtk errors identify sections by index,
    and a program with multiple `.text` sections renames earlier ones to `.text3` etc. in `splits.txt`)."""
    _, names = _splits_sections(root / "config" / game_id / "splits.txt")
    if 0 <= index < len(names) and names[index]:
        return names[index]
    return None


def _section_name(root: Path, game_id: str, index: int) -> str:
    """Resolve dtk's section `index` to its name in `splits.txt`, else `.text`."""
    return _splits_section(root, game_id, index) or ".text"


def _is_function_list(dol: bytes, end: int) -> bool:
    """Whether the program's last section before address `end` is what CodeWarrior links as .ctors: addresses of
    code, then only nulls."""
    sections = list(zip(*_dol_tables(dol)))
    code = [(start, start + size) for _, start, size in sections[:DOL_TEXT_SECTIONS]]
    _, offset, size = max(((start, offset, size) for offset, start, size in sections if size and start < end),
                          default=(0, 0, 0))
    words = struct.unpack_from(f">{size // 4}I", dol, offset)
    listed = words[:words.index(0)] if 0 in words else words
    return bool(listed) and not any(words[len(listed):]) and all(any(lo <= w < hi for lo, hi in code) for w in listed)


def _name_ctors_dtors(root: Path, game_id: str, dol: bytes, log_tail: str) -> list[str] | None:
    """dtk calls the program's first list of functions .ctors and its second .dtors. When the real .ctors ends in more
    than one null it isn't taken for a list, so .dtors gets its name: the first analysis then labels one address both
    _dtors and _ctors, the next reads only the second of them back, and stops at a cyclic link order (#316). Give the
    section with the _dtors label its name, and .ctors to the one before it when it's a list of functions, as
    CodeWarrior's layout has them, and let dtk analyse the program again (its symbols name sections, so they start
    over). Returns the names given; None when that isn't what's wrong."""
    config = root / "config" / game_id
    lines, names = _splits_sections(config / "splits.txt")
    if _CYCLE not in log_tail or not _DOL_ERROR.search(log_tail) or ".dtors" in names or names.count(".ctors") != 1:
        return None
    symbols = config / "symbols.txt"
    text = _read(symbols) if symbols.exists() else ""
    label = re.search(r"^_dtors = \.ctors:0x([0-9A-Fa-f]{8});", text, re.M)
    if not label or not re.search(rf"^_ctors = \.ctors:0x{label.group(1)};", text, re.M):
        return None
    at = names.index(".ctors")
    named = {at: ".dtors"}
    if at and _is_function_list(dol, int(label.group(1), 16)):
        named[at - 1] = ".ctors"
    for i, name in named.items():
        align = re.search(r"align:\d+", lines[i])
        lines[i] = f"\t{name:<11} type:rodata" + (f" {align.group(0)}" if align else "")
    (config / "splits.txt").write_text("Sections:\n" + "\n".join(lines) + "\n", encoding="utf-8")
    symbols.unlink()
    return [named[i] for i in sorted(named)]


def _unique_in(path: Path) -> list[str]:
    lines, names = _splits_sections(path)
    if not lines:
        return []
    renamed = []
    for i, name in enumerate(names):
        if name and names.count(name) > 1 and name in names[i + 1:]:
            new, k = f"{name}{i}", i  # letters and digits only: dtk reads no other section names in symbols.txt
            while new in names:
                k += 1
                new = f"{name}{k}"
            names[i] = new
            lines[i] = f"\t{new:<11} {_SECTION_LINE.match(lines[i]).group(2).strip()}"  # dtk's own layout
            renamed.append(new)
    if renamed:
        path.write_text("Sections:\n" + "\n".join(lines) + "\n", encoding="utf-8")
        (path.parent / "symbols.txt").unlink(missing_ok=True)
    return renamed


def _name_entry(root: Path, game_id: str, dol: bytes) -> bool:
    """CodeWarrior links from __start: make sure the program's entry point carries that name."""
    path = root / "config" / game_id / "symbols.txt"
    if not path.exists():
        return False
    text = path.read_text(encoding="utf-8")
    if re.search(r"^__start = ", text, re.M):
        return False
    entry = struct.unpack_from(">I", dol, DOL_ENTRY_AT)[0]
    new, n = re.subn(rf"^\w+ = (\.(?:init|text)\d*):0x{entry:08X};", rf"__start = \1:0x{entry:08X};", text, count=1, flags=re.M)
    if n:
        path.write_text(new, encoding="utf-8")
    return bool(n)


_OVERLAP = re.compile(r"Overlapping functions (\d+):0x([0-9A-Fa-f]+)-\d+:0x([0-9A-Fa-f]+) -> \d+:0x([0-9A-Fa-f]+)")
_DOL_ERROR = re.compile(r"While processing object '[^']*' \(module ID 0\)")
_DOL_LOAD_ERROR = re.compile(r"While loading object '[^']*\.dol'")


def differing_files(root: Path, game_id: str, log_tail: str) -> list[str] | None:
    """The files that rebuilt but not into the game's bytes, when that's what the build's failure is (its checksum
    step: dtk asked again, as the build's output can be too long to keep); None when something else failed."""
    if not re.search(r"\.(dol|rel): \S*FAILED|build\.sha1", log_tail) or "internal linker error" in log_tail:
        return None
    if any(e != f"build/{game_id}/ok" for e in re.findall(r"^FAILED: (?:\[code=\d+\] )?(\S+)", log_tail, re.M)):
        return None  # another step failed (what's on disk may be from an earlier build)
    res = subprocess.run(capped([_dtk(), "shasum", "-c", f"config/{game_id}/build.sha1"]), cwd=root, capture_output=True,
                         text=True, timeout=DTK_SECONDS, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    lines = [re.sub(r"\x1b\[[0-9;]*m", "", ln) for ln in (res.stdout + res.stderr).splitlines()]
    results = [re.match(r"^(\S+\.(?:dol|rel)): (OK|FAILED)$", ln) for ln in lines]
    if any(m is None for m, ln in zip(results, lines) if re.search(r"\.(dol|rel)\b", ln)):
        return None  # a file is missing or unreadable: the build didn't get that far
    failed = [Path(m.group(1)).name for m in results if m and m.group(2) == "FAILED"]
    return failed or None


def _overlap_hint(root: Path, game_id: str, log_tail: str) -> str | None:
    """dtk stops at "Overlapping functions A-B -> C" when hand-written code looks like a function starting inside
    another: Mario Kart Wii's DWCi_Np_CPUCopyFast, a copy routine with entry points of its own, which dtk's first
    analysis cuts in two and then can't read back. The fix is the community's: one function. A function of dtk's
    that ends right where A starts gets A's code too (up to B); otherwise A is declared to end where C starts.
    Returns the address it changed, or None when there's nothing left to try."""
    m = _OVERLAP.search(log_tail)
    if not m or not _DOL_LOAD_ERROR.search(log_tail):
        return None
    sec_idx = int(m.group(1))
    start, end, inner = int(m.group(2), 16), int(m.group(3), 16), int(m.group(4), 16)
    # #316: resolve the section index from splits.txt (e.g. `.text3` on a DOL with multiple `.text` sections)
    # instead of hardcoding `.text`, which would point at the last `.text` range after `_unique_sections`.
    section = _section_name(root, game_id, sec_idx)
    path = root / "config" / game_id / "symbols.txt"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    line_re = rf"^(\S+) = {re.escape(section)}:0x([0-9A-Fa-f]{{8}});(.*?)size:0x([0-9A-Fa-f]+)(.*)$"
    lines = text.splitlines()
    at = next((i for i, ln in enumerate(lines) if (mm := re.match(line_re, ln)) and int(mm.group(2), 16) == start), None)
    before = next((i for i, ln in enumerate(lines) if (mm := re.match(line_re, ln))
                   and int(mm.group(2), 16) + int(mm.group(4), 16) == start and "type:function" in ln), None)
    if before is not None:  # one function: the one before takes A's code
        mm = re.match(line_re, lines[before])
        lines[before] = f"{mm.group(1)} = {section}:0x{mm.group(2)};{mm.group(3)}size:0x{end - int(mm.group(2), 16):X}{mm.group(5)}"
        if at is not None:
            del lines[at]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return f"0x{int(mm.group(2), 16):08X}"
    size = f"size:0x{inner - start:X}"
    if at is not None:
        if re.search(rf"\b{size}\b", lines[at]):
            return None  # already said: dtk didn't take it
        mm = re.match(line_re, lines[at])
        lines[at] = f"{mm.group(1)} = {section}:0x{mm.group(2)};{mm.group(3)}{size}{mm.group(5)}"
    else:
        lines = [ln for ln in lines if not re.match(rf"^\S+ = \S+:0x{start:08X};", ln)]
        lines.append(f"fn_{start:08X} = {section}:0x{start:08X}; // type:function {size}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f"0x{start:08X}"


_CYCLE = "Cyclic dependency encountered while resolving link order"
# A line of dtk's own, by its level: a game's string is printed as it is, so one of several lines goes on without it
_LINK_ORDER_LINE = re.compile(r"^ *(?:DEBUG|INFO|WARN|ERROR) (?!.*Found (?:wide )?string ')"
                              r".*(?:Adding dependency |Skipping split |[._][cd]tors\b)")


def _explain_cycle(root: Path, game_id: str, log_tail: str, log) -> None:
    """dtk couldn't put the program's files in one order (#316). Its error names the files of the cycle, not the
    sections that disagree: only its debug log has those. Analyse once more with it, and keep what it says of the link
    order, and its error (stderr has only that), as link-order.txt beside the files it read, which the app keeps of a
    failed import. Not the whole log: that also prints the game's strings."""
    if _CYCLE not in log_tail:
        return
    log("asking decomp-toolkit which sections disagree")
    try:
        res = subprocess.run(capped([_dtk(), "-L", "debug", "--no-color", "dol", "split", "--no-update",
                                     f"config/{game_id}/config.yml", f"build/{game_id}"]), cwd=root, capture_output=True,
                             text=True, timeout=DTK_SECONDS, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        lines = [re.sub(r"\x1b\[[0-9;]*m", "", ln) for ln in res.stdout.splitlines()]
        (root / "config" / game_id / "link-order.txt").write_text(
            "".join(f"{ln}\n" for ln in lines if _LINK_ORDER_LINE.search(ln)) + res.stderr, encoding="utf-8")
    except (OSError, subprocess.SubprocessError) as e:  # (the import's own error is the one to show)
        log(f"decomp-toolkit didn't say: {e}")


_MISSING_FUNCTION = re.compile(r"Failed to find function symbol @ (\d+):0x([0-9A-Fa-f]{8})")


def _dol_read(dol: bytes, address: int, size: int) -> bytes:
    """`size` bytes of the program at `address` (empty when no section of the file holds them)."""
    for offset, start, length in zip(*_dol_tables(dol)):
        if length and start <= address and address + size <= start + length:
            return dol[offset + address - start:offset + address - start + size]
    return b""


def _exception_table_size(dol: bytes, address: int, sections: list[tuple[str, int, int]]) -> int | None:
    """The size the game's exception table gives the function at `address`: extabindex is a list of 12-byte entries
    (function, size, its extab entry), in the section dtk names extabindex."""
    for name, start, size in sections:
        if name != "extabindex":
            continue
        table = _dol_read(dol, start, size)
        for at in range(0, len(table) - EXTAB_ENTRY_BYTES + 1, EXTAB_ENTRY_BYTES):
            fn, length, _ = struct.unpack_from(">III", table, at)
            if fn == address and 0 < length < MAX_FUNCTION_BYTES:
                return length
    return None


def _declare_function(root: Path, game_id: str, dol: bytes, log_tail: str) -> tuple[str, int] | None:
    """dtk's analysis ends a function at a zeroed word inside it (CodeWarrior leaves some in real functions: RoadKill
    at 0x8004C13C), and then the function its exception table lists doesn't exist ("Failed to find function symbol").
    Declare it in symbols.txt with the table's size (dtk keeps the symbols it's given). Returns (address, size)."""
    m = _MISSING_FUNCTION.search(log_tail)
    if not m or not _DOL_ERROR.search(log_tail):
        return None  # (a module's table is relocated at load time: its addresses aren't in the file)
    sec_idx, address = int(m.group(1)), int(m.group(2), 16)
    sections = _dtk_sections(dol)
    size = _exception_table_size(dol, address, sections)
    section = next((s for s in sections if s[1] <= address < s[1] + s[2]), None)
    if size is None or section is None:
        return None
    sec_name = _splits_section(root, game_id, sec_idx) or section[0]
    path = root / "config" / game_id / "symbols.txt"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if re.search(rf"^\S+ = {re.escape(sec_name)}:0x{address:08X}; // type:function size:0x{size:X}\b", text, re.M):
        return None  # already declared, and dtk still fails: something else is wrong
    lines = [ln for ln in text.splitlines() if not re.match(rf"^\S+ = \S+:0x{address:08X};", ln)]
    lines.append(f"fn_{address:08X} = {sec_name}:0x{address:08X}; // type:function size:0x{size:X}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f"0x{address:08X}", size


def _dtk_sections(dol: bytes) -> list[tuple[str, int, int]]:
    """(name, address, size) of the program's sections, named as dtk names them."""
    with tempfile.TemporaryDirectory(prefix="decompwtf-dol-") as tmp:
        (Path(tmp) / "main.dol").write_bytes(dol)
        res = subprocess.run(capped([_dtk(), "dol", "info", str(Path(tmp) / "main.dol")]), capture_output=True,
                             text=True, timeout=DTK_SECONDS, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    table = res.stdout.split("Sections:", 1)[-1].split("\n\n", 1)[0]
    return [(m.group(1), int(m.group(2), 16), int(m.group(3), 16))
            for m in re.finditer(r"^[ \t]*(\S+) \| 0x([0-9A-Fa-f]+)\s*\| 0x([0-9A-Fa-f]+)\s*\|", table, re.M)]


def _code_units(root: Path, game_id: str) -> list[tuple[str | None, int, int, str]]:
    """(module or None for the program, start, end, section) of the code regions dtk split out automatically (not
    .init: hand-written start-up). A module's addresses are offsets in its section, as its splits.txt has them."""
    from elftools.elf.elffile import ELFFile

    cfg = json.loads((root / "build" / game_id / "config.json").read_text(encoding="utf-8"))
    out = []
    for module, units in [(None, cfg.get("units") or []),
                          *[(m.get("name"), m.get("units") or []) for m in (cfg.get("modules") or [])]]:
        for unit in units:
            m = re.match(r"auto_\d+_([0-9A-F]{8})_(\w+)$", unit.get("name", ""))
            if not m or not re.fullmatch(r"text\d*", m.group(2)):
                continue
            sec_name = f".{m.group(2)}"
            with open(root / unit["object"], "rb") as f:
                sec = ELFFile(f).get_section_by_name(sec_name)
                size = sec["sh_size"] if sec is not None else 0
            if size:
                start_ = int(m.group(1), 16)
                out.append((module, start_, start_ + size, sec_name))
    return sorted(out, key=lambda u: (u[0] or "", u[1]))


def _drop_module(root: Path, game_id: str, log_tail: str) -> list[str] | None:
    """A REL module decomp-toolkit can't analyse is left out (its code isn't decompiled; the game keeps the original
    module): Mario Party 6's m433Dll refers to an address the program doesn't have ("Failed to locate DOL section"),
    and the community's MP6 decomp leaves it out the same way. When what it lacks is another module ("Failed to
    locate module 1": Sonic Adventure DX's event modules all need one the disc keeps compressed), every module that
    needs that one is left out at once, not one per analysis. Returns their names."""
    m = re.search(r"Failed: [^\n]*\bmodule (\w+)", log_tail)
    if not m:
        return None
    cfg = root / "config" / game_id / "config.yml"
    text = cfg.read_text(encoding="utf-8")
    blocks = {b.group(1): b for b in re.finditer(r"^- object: [^\n]*/(\w+)\.rel\n(?:  [^\n]*\n)*", text, re.M)}
    if m.group(1) not in blocks:
        return None
    names = [m.group(1)]
    if (need := re.search(r"Failed to locate module (\d+)", log_tail)):
        ob = re.search(r"^object_base:\s*(\S+)", text, re.M)
        base = root / ob.group(1) if ob else root
        for name, block in blocks.items():
            obj = re.match(r"- object: (\S+)", block.group(0)).group(1)
            try:
                data = (base / obj).read_bytes() if ":" not in obj else b""
            except OSError:
                continue
            if name not in names and int(need.group(1)) in rel_imports(data):
                names.append(name)
    why = m.group(0)[8:].strip() + (f" ({need.group(0)})" if need and need.group(0) not in m.group(0) else "")
    for name in names:
        block = blocks[name]
        left_out = f"# left out: decomp-toolkit can't analyse it ({why})\n" \
            + "".join(f"# {ln}\n" for ln in block.group(0).splitlines())
        text = text.replace(block.group(0), left_out, 1)
    cfg.write_text(text, encoding="utf-8")
    sha = root / "config" / game_id / "build.sha1"
    if sha.exists():
        sha.write_text("".join(ln for ln in sha.read_text(encoding="utf-8").splitlines(keepends=True)
                               if not any(f"/{n}/{n}.rel" in ln for n in names)), encoding="utf-8")
    return names


def _create_code_sources(root: Path, game_id: str) -> list[str]:
    """Give each auto code unit from `config.json` a source file and its entry in `splits.txt`. REL addresses are
    section offsets, so a renamed code section (e.g. `.text1`) keeps its section name in the file path to avoid
    colliding with `.text` at offset 0."""
    config = root / "config" / game_id
    sources = []
    splits: dict[str | None, str] = {}
    for module, start, end, section in _code_units(root, game_id):
        path = config / "splits.txt" if module is None else config / "rels" / module / "splits.txt"
        if module not in splits:
            splits[module] = path.read_text(encoding="utf-8").rstrip("\n") + "\n"
        sec = section.lstrip(".")
        name = f"auto/text_{start:08X}.c" if module is None else f"auto/{module}/{sec}_{start:08X}.c"
        sources.append(name)
        splits[module] += f"\n{name}:\n\t{section:<11} start:0x{start:08X} end:0x{end:08X}\n"
        src = root / "src" / name
        src.parent.mkdir(parents=True, exist_ok=True)
        where = "" if module is None else f" of {module}"
        src.write_text(f'/* Functions from 0x{start:08X} to 0x{end:08X}{where}, found by decomp-toolkit. */\n'
                       f'#include "common.h"\n', encoding="utf-8")
    for module, text in splits.items():
        (config / "splits.txt" if module is None else config / "rels" / module / "splits.txt").write_text(text, encoding="utf-8")
    return sources


def create(root: Path, game: Path, *, compiler: str | None = None, log=print) -> dict:
    """Make the project in `root` (which must not exist yet) and build it once. Returns facts about the game."""
    info = game_info(game)
    gid, platform = info["id"], info["platform"]
    compiler = compiler or (WII_DEFAULT if platform == "wii" else GC_DEFAULT)
    template = toolchains.ensure("dtk-template", log=log)
    shutil.copytree(template, root, ignore=shutil.ignore_patterns(".decompnet-toolchain.json"))
    for placeholder in ("orig/GAMEID", "config/GAMEID"):
        shutil.rmtree(root / placeholder, ignore_errors=True)
    orig, config = root / "orig" / gid, root / "config" / gid
    (orig / "sys").mkdir(parents=True)
    config.mkdir(parents=True)
    if info["kind"] == "dol":
        (orig / "sys" / "main.dol").write_bytes(info["dol"])
    else:
        try:
            (orig / game.name).hardlink_to(game)
        except OSError:
            shutil.copyfile(game, orig / game.name)
    sha1 = hashlib.sha1(info["dol"]).hexdigest()
    packed: list[str] = []
    modules = disc_modules(game, packed) if info["kind"] == "disc" else []
    if modules:
        log(f"{len(modules)} REL modules on the disc: analysed with the program")
    if packed:
        log(f"{len(packed)} more modules are compressed (Sega's SaCompGC: {', '.join(Path(p).name for p in packed[:4])}"
            f"{', ...' if len(packed) > 4 else ''}): decompdecomp can't read those yet, so they and the modules that need "
            "them aren't decompiled")
    # Modules that are never loaded together may share an id (Mario Party's minigames all do): a reference to
    # "module 1" then can't be resolved, and each links against the program only, as the community's projects set it
    shared_ids = len({m[3] for m in modules}) < len(modules)
    (config / "config.yml").write_text(f"""# Made by decompdecomp. See config.example.yml for every option.
object_base: orig/{gid}
object: sys/main.dol
hash: {sha1}
symbols: config/{gid}/symbols.txt
splits: config/{gid}/splits.txt
mw_comment_version: {comment_version(compiler)}
detect_objects: true
detect_strings: true
write_asm: true
""" + ("modules:\n" + "".join(f"""- object: {path}
  hash: {rel_sha1}
  symbols: config/{gid}/rels/{name}/symbols.txt
  splits: config/{gid}/rels/{name}/splits.txt
""" + ("  links: []\n" if shared_ids else "") for name, path, rel_sha1, _ in modules) if modules else ""), encoding="utf-8")
    for name, *_ in modules:
        (config / "rels" / name).mkdir(parents=True, exist_ok=True)
    (config / "build.sha1").write_text(f"{sha1}  build/{gid}/main.dol\n" + "".join(
        f"{rel_sha1}  build/{gid}/{name}/{name}.rel\n" for name, _, rel_sha1, _ in modules), encoding="utf-8")
    (root / "include").mkdir(exist_ok=True)
    (root / "include" / "common.h").write_text(TYPES_H, encoding="utf-8")
    _write_configure(root, gid, compiler, [], rels=bool(modules))

    fp = ForkProject(root)
    log(f"analysing {info['title']} ({gid}) with decomp-toolkit")
    ok, tail = _build(fp, log)
    closest: tuple[int, str] | None = None  # (files that differ, linker): the linker that came closest
    for _ in range(REPAIRS_MAX):  # what a real game needs that dtk's defaults don't do: one repair at a time, then again
        if ok:
            break
        if _name_entry(root, gid, info["dol"]):
            log("the program's entry point is __start (CodeWarrior links from it)")
        elif (hint := _overlap_hint(root, gid, tail)):
            log(f"code at {hint} is hand-written, with branch targets of its own: analysing again")
        elif (renamed := _unique_sections(root, gid)):
            log(f"the program has sections of its own (named {', '.join(renamed)} here): analysing again")
        elif (named := _name_ctors_dtors(root, gid, info["dol"], tail)):
            log(f"decomp-toolkit took the program's .dtors section for .ctors: named {' and '.join(named)}, analysing again")
        elif (named := _standard_module_sections(root, gid)):
            log(f"named module sections decomp-toolkit couldn't ({', '.join(named[:4])}{', ...' if len(named) > 4 else ''}): "
                "analysing again")
        elif (declared := _declare_function(root, gid, info["dol"], tail)):
            log(f"the program's exception table has a function decomp-toolkit's analysis stopped short of (a zeroed "
                f"word inside its code): declared {declared[0]} ({declared[1]} bytes), analysing again")
        elif (dropped := _drop_module(root, gid, tail)):
            need = re.search(r"Failed to locate module (\d+)", tail)
            what = (f"the module {dropped[0]}" if len(dropped) == 1 else
                    f"{len(dropped)} modules ({', '.join(dropped[:4])}{', ...' if len(dropped) > 4 else ''})")
            log(f"left out {what}: decomp-toolkit can't analyse "
                + (f"them without module {need.group(1)}, which isn't among the modules decompdecomp could read"
                   + (" (the disc keeps some compressed)" if packed else "") if need else "it")
                + " (the community's decomps of games like this leave such modules out too); the game keeps your copy's")
        elif (newer := _next_linker(compiler, tail)):
            if (diff := differing_files(root, gid, tail)) is not None and (closest is None or len(diff) < closest[0]):
                closest = (len(diff), compiler)
            log(f"CodeWarrior's {compiler} linker can't link this game into its bytes: trying {newer}")
            compiler = newer
            _use_linker(root, gid, compiler, [], bool(modules))
        else:
            break
        ok, tail = _build(fp, log)
    diff = None if ok else differing_files(root, gid, tail)
    if not ok and closest is not None and closest[1] != compiler and (diff is None or closest[0] <= len(diff)):  # the closest (earliest of equals)
        compiler = closest[1]
        _use_linker(root, gid, compiler, [], bool(modules))
        ok, tail = _build(fp, log)
        diff = None if ok else differing_files(root, gid, tail)
    if not ok and diff is None:
        _explain_cycle(root, gid, tail, log)
        raise ForkError(f"the first build failed:\n{tail[-1500:]}")
    if diff:  # decompiling works per function; the whole game doesn't rebuild into its bytes yet (link order...)
        log(f"note: {len(diff)} of the game's files don't rebuild byte for byte yet ({', '.join(diff[:5])}"
            f"{', ...' if len(diff) > 5 else ''}). Decompiling works anyway: every function is compared with your copy's.")

    sources = _create_code_sources(root, gid)
    _write_configure(root, gid, compiler, sources, rels=bool(modules))
    log(f"{len(sources)} source files for agents to write into")
    ok, tail = _build(fp, log)
    if not ok and (differing_files(root, gid, tail) is None or not diff):
        _explain_cycle(root, gid, tail, log)
        raise ForkError(f"the project didn't rebuild the game identically after adding source files:\n{tail[-1500:]}")
    rebuild = {"identical": True, "detail": "identical"} if ok else {
        "identical": False, "detail": f"{len(diff)} files differ: {', '.join(diff[:8])}{', ...' if len(diff) > 8 else ''}"}

    aside = set_aside_library_functions(root, gid)
    if aside:
        log(f"{aside} functions are library code decomp-toolkit's signatures know (Nintendo's SDK, MetroTRK, "
            "Metrowerks' runtime and MSL): set aside, out of the agents' way and the progress")

    (root / ".decomp.wtf.json").write_text(json.dumps({
        "created": "from scratch", "platform": platform, "version": gid, "compiler": compiler,
        "game": {"what": "your copy of the game", "path": f"orig/{gid}/" + ("sys/main.dol" if info["kind"] == "dol" else game.name),
                 "sha1": hashlib.sha1((orig / "sys" / "main.dol").read_bytes()).hexdigest() if info["kind"] == "dol" else None},
        # a project that doesn't rebuild identically yet builds what decompiling needs (not its checksum step)
        "setup": [["python", "configure.py", *tool_args()], ["ninja"] if ok else ["ninja", "all_source", f"build/{gid}/report.json"]],
        "rebuild": rebuild,
        "analysis": 1,  # what on_start gives a project made before (GameCube.ANALYSIS): the library code set aside
    }, indent=2), encoding="utf-8")
    (root / "README.example.md").unlink(missing_ok=True)
    with open(root / ".gitignore", "a", encoding="utf-8") as f:
        f.write("\n# decompdecomp\n.decomp-wtf/\n")
    (root / "README.md").write_text(f"""# {info['title']} ({gid}) decompilation

Started from scratch with [decompdecomp](https://github.com/decompteam/decompdecomp) on [dtk-template](https://github.com/encounter/dtk-template),
the layout GameCube and Wii decomps use. Every build rebuilds `main.dol` and checks it against your copy, byte for byte.

1. Put your own copy of the game in `orig/{gid}/` (never commit it).
2. `python configure.py` (downloads the tools it needs), then `ninja`.
3. Decompiled code goes in `src/`; `objdiff` (objdiff.json) shows each function's progress.

Compiler: CodeWarrior {compiler} (change `config.linker_version` in configure.py if the game used another).
""", encoding="utf-8")
    if shutil.which("git"):
        for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
                    ["git", "-c", "user.name=decompdecomp", "-c", "user.email=noreply@decompdecomp.invalid", "commit", "-q", "-m",
                     f"Start the {gid} decompilation (decompdecomp, dtk-template)"]):
            subprocess.run(cmd, cwd=root, capture_output=True, creationflags=NO_WINDOW)
    return {"platform": platform, "id": gid, "title": info["title"], "compiler": compiler, "sources": len(sources),
            "rebuild": rebuild}
