"""Free matches from identical functions: code the game has more than once.

Games are full of functions compiled from the same source: Mario Party 6's 80 minigame modules each link the
same helpers, libraries are inlined into many files, and an SDK's functions are identical from one game to the
next. Two functions are twins when their machine code is the same once the addresses their relocations fill in
are masked (and the relocations are of the same kinds at the same places). A quarter of Mario Party 6's
unmatched functions have a matched twin.

When one twin matches, its code is tried for every other twin, with the names it refers to swapped for the ones
the other twin's relocations name (function and globals by name: `fn_1_3F7C` becomes `fn_1_A2C0`), and the
judge decides, as for any attempt: a twin that only looks the same (other constants, other types) doesn't match.
This runs as the first part of autopilot, and again for a function's twins whenever it matches. No agent time,
no tokens.
"""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import re
import sqlite3
import threading
import time
from collections import OrderedDict, defaultdict
from dataclasses import asdict, dataclass, field
from io import BytesIO
from itertools import chain
from pathlib import Path

from .. import arch, similarity
from ..elfobj import MASKS_BY_ARCH, Reloc, mask_relocs
from ..network import NetworkError
from ..project import compiler_for
from ..read_cache import ReadPending, patiently
from ..repair_feedback import inherit_capture_policy, without_capture
from .donor_index import KINDS as DONOR_KINDS
from .donor_index import DonorIndex
from .purpose_work import Executor

log = logging.getLogger("decompdecomp")
IDENT = re.compile(r"^[A-Za-z_]\w*$")
_MACHINE = {"EM_PPC": ("ppc", "big"), "EM_PPC64": ("ppc64", "big"), "EM_MIPS": ("mips", None), "EM_ARM": ("arm", "little"),
            "EM_X86_64": ("x86_64", "little")}
_CACHE_VERSION = 10  # of twins.json: 2 added why code is hand-written assembly, 3 ARM's BIOS call stubs, 4 ARM's
# system instructions, 5 COFF objects (PC) and the C names of their symbols, 6 MIPS NOP-only targets, 7 x86-64 ELF
# objects (PS4), 8 stores the masked prefix for locating donor code inside a ROM function; 9 stores the ELF relocation layout;
# 10 stores the raw function digest for ordering donor candidates.
# A twin's code that didn't match isn't tried again for this long while neither function's code changes (the
# same source gives the same result): every agent start's pass would otherwise redo hundreds of compiles (Mario
# Party 6: about 900, 15 minutes beside the agents). After a while it's tried again: a header can have changed.
MISS_TTL = 24 * 3600
# Across games, functions this small are the same everywhere (a return, a stub): they match on their own anyway
ACROSS_MIN_BYTES = 32
SHORT_TRANSFER_BYTES = 1  # an explicit search can verify short C without transferring its name

FORK_PRINTS_TTL = 10 * 60  # a fork's target objects are looked at again after this long (they can be rebuilt)
WHOLE_WORD = (0, 4, 0xFFFFFFFF)  # a relocation of a type MASKS_BY_ARCH doesn't know: its whole word is masked
LABELS_BACK, LABEL_REACH = 64, 0x10000  # rom_renames looks this many labels down, at most this many bytes below
SQL_CHUNK = 500  # ids per IN (...): under SQLite's limit of variables in one statement
PRINTS_OF_LIMIT = 256  # functions whose fingerprints are made on their own (Twins.prints_of); more: the whole set
WHY_CHARS = 300  # how much of a compiler's message a miss keeps
AFTER_MATCH_RETRIES = 3  # times a failed after-match batch is put back before it waits for the next full pass
AFTER_MATCH_BACKOFF = 30  # seconds before the retry, times the failures so far (at most 5 minutes)
UNDECLARED_RETRIES = 4  # names a fork twin's file declares later, declared and built again, at most
_GENERATED = ("__dt__", "__ct__", "__sinit", "__vt__")  # C++ code the compiler writes: nothing to copy




def transfer_min_bytes(job):
    return SHORT_TRANSFER_BYTES if getattr(job, 'cross_exhaustive', False) else ACROSS_MIN_BYTES


def prefer_own_compilers(sources: list, wanted: dict, own) -> None:
    """Donors built with the compiler of a function that wants them first: the function's own compiler (its range's
    or its verified profile), not the game's default, which a function in another range doesn't use."""
    keys = {fp: {own(b) for b in found} for fp, found in wanted.items()}
    sources.sort(key=lambda a: a["compiler"] not in keys.get(a["fingerprint"], ()))


@dataclass
class Print:
    """A function's fingerprint: masked code + relocation layout, and what each relocation refers to."""
    key: str
    refs: list[str]  # the name each relocation refers to, in order (sections as ".data" etc.)
    size: int
    addrs: list[int] = field(default_factory=list)  # ROM projects: the address each relocation fills in
    asm: str = ""  # why no compiler makes this code (asm_reason: consoles/, arch/), or ""
    name: str = ""  # how C writes the function's own name, where its symbol isn't that (Visual C++'s _f@8: f)
    prefix: str = ""  # first eight masked bytes, for finding a function inside a merged ROM entry
    layout: list[tuple[int, int]] | None = None  # ELF relocation offsets and types
    raw_digest: str = ""  # rank identical instruction bytes before masked matches
    alt_key: str = ""  # the key with the address pairs the split didn't record as relocations masked too (MIPS), or ""


def _mask(code: bytearray, relocs: list[tuple[int, int]], arch: str, order: str) -> None:
    for off, rtype in relocs:
        delta, length, mask = MASKS_BY_ARCH.get((arch, rtype), MASKS_BY_ARCH.get(("thumb", rtype), WHOLE_WORD))
        at = off + delta
        if at < 0 or at + length > len(code):
            continue
        val = int.from_bytes(code[at:at + length], order)
        code[at:at + length] = (val & ~mask & ((1 << (8 * length)) - 1)).to_bytes(length, order)


def _key(code: bytes, layout: list[tuple[int, int]]) -> str:
    digest = hashlib.sha1(code)
    digest.update(repr(layout).encode())
    return digest.hexdigest()


def _raw_digest(code: bytes) -> str:
    return hashlib.blake2b(code, digest_size=16).hexdigest()


def coff_prints(data: bytes) -> dict[str, Print]:
    """object_prints for a COFF object (a PC project's targets: a section per function), its names as C writes them
    (coffobj.c_name: `_func_0041B470@8` is func_0041B470), so a twin's code is renamed where its C says them; a jump
    table's own labels by their place in the function, the same in every twin."""
    from .. import coffobj

    out: dict[str, Print] = {}
    # (an AMD64 object's ADDR64 is type 1, as ELF's R_X86_64_64: x86_64's masks fill its 8 bytes)
    processor = "x86_64" if coffobj.is_x64(data) else "x86"
    for owner, raw, relocs in coffobj.sections(data):
        if not owner:
            continue
        code = bytearray(raw)
        _mask(code, [(off, kind) for off, kind, *_ in relocs], processor, "little")
        refs = [f"$L+{value:X}" if section else coffobj.c_name(name) for _, _, name, section, value in relocs]
        out[owner] = Print(_key(bytes(code), [(off, kind) for off, kind, *_ in relocs]), refs, len(raw),
                           name=coffobj.c_name(owner), raw_digest=_raw_digest(raw))
    return out


def object_prints(data: bytes) -> dict[str, Print]:
    """Fingerprints of every function an object file defines, by symbol, with whether its code is hand-written
    assembly where its processor tells that without its console's facts (PowerPC: arch/)."""
    from elftools.elf.elffile import ELFFile
    from elftools.elf.relocation import RelocationSection

    from .. import coffobj

    if coffobj.is_coff(data):
        return coff_prints(data)

    elf = ELFFile(BytesIO(data))
    arch_id, order = _MACHINE.get(elf["e_machine"], ("", None))
    order = order or ("little" if elf.little_endian else "big")
    symtab = elf.get_section_by_name(".symtab")
    if symtab is None or not arch_id:
        return {}
    processor = arch.get(arch_id)
    reason = processor.asm_reason if not processor.asm_needs_console else processor.padding_reason
    by_section: dict[int, list] = defaultdict(list)
    modes: dict[int, list[tuple[int, bool]]] = defaultdict(list)  # ARM: section -> (address, Thumb?) of $a/$t
    for s in symtab.iter_symbols():
        if s["st_info"]["type"] == "STT_FUNC" and isinstance(s["st_shndx"], int) and s["st_size"] > 0 and s.name:
            by_section[s["st_shndx"]].append(s)
        elif arch_id == "arm" and s.name.split(".")[0] in ("$a", "$t") and isinstance(s["st_shndx"], int):
            modes[s["st_shndx"]].append((s["st_value"], s.name.startswith("$t")))
    out: dict[str, Print] = {}
    for shndx, syms in by_section.items():
        sec = elf.get_section(shndx)
        if sec["sh_type"] == "SHT_NOBITS":
            continue
        raw = sec.data()
        code = bytearray(raw)
        rels: list[tuple[int, int, str]] = []
        for rs in elf.iter_sections():
            if not isinstance(rs, RelocationSection) or rs["sh_info"] != shndx:
                continue
            table = elf.get_section(rs["sh_link"])
            for r in rs.iter_relocations():
                sym = table.get_symbol(r["r_info_sym"])
                name = elf.get_section(sym["st_shndx"]).name if sym["st_info"]["type"] == "STT_SECTION" and \
                    isinstance(sym["st_shndx"], int) else sym.name
                rels.append((r["r_offset"], r["r_info_type"], name))
        rels.sort()
        _mask(code, [(o, t) for o, t, _ in rels], arch_id, order)
        section_modes = sorted(modes[shndx])
        for s in syms:
            lo = s["st_value"] & ~1 if arch_id == "arm" else s["st_value"]  # (bit 0: a Thumb function)
            function = raw[lo:lo + s["st_size"]]
            mine = [(o - lo, t, n) for o, t, n in rels if lo <= o < lo + s["st_size"]]
            facts = {}
            if arch_id == "arm":  # its mode: bit 0, else the mapping symbol it starts under (dsd's objects)
                at = [t for a, t in section_modes if a <= lo]
                facts["thumb"] = True if s["st_value"] & 1 else (at[-1] if at else None)
            out[s.name] = Print(_key(bytes(code[lo:lo + s["st_size"]]), [(o, t) for o, t, _ in mine]),
                                [n for _, _, n in mine], s["st_size"],
                                prefix=code[lo:lo + 8].hex(), layout=[(o, t) for o, t, _ in mine],
                                asm=(reason(function, order == "big", **facts) or "") if reason else "",
                                raw_digest=_raw_digest(function))
    return out


# MIPS: an instruction that uses a register `lui` just loaded, with the offset that completes the address
_LO_USERS = {0x09, 0x20, 0x21, 0x23, 0x24, 0x25, 0x28, 0x29, 0x2B, 0x31, 0x35, 0x39, 0x3D, 0x37, 0x3F}
_RAM_END = 0x80800000  # (the console's 8 MB of RAM in KSEG0: an address a `lui` pair can name)


def unrecorded_pairs(raw: bytes, known: set[int], big_endian: bool) -> list[tuple[int, int]]:
    """MIPS code's address pairs the split left out of the relocations: [(offset, type)], types 5 (the `lui`'s HI16)
    and 6 (the instruction that adds the low half). A segment the game loads at run time can come without them
    (the same libultra routine as the game's boot copy, one with its `%hi/%lo` pairs recorded and one without), and
    the two then fingerprint differently though every instruction but those addresses is the same."""
    return [(off, rtype) for off, rtype, _ in address_pairs(raw, known, big_endian)]


def address_pairs(raw: bytes, known: set[int], big_endian: bool) -> list[tuple[int, int, int]]:
    """unrecorded_pairs with the address each pair forms: [(offset, type, address)]. A pair counts when it forms an
    address in the console's RAM and nothing rewrote the register between its halves. A join uses it too: pieces of
    one function cut apart (a `lui` at the end of one, its `lw` at the start of the next), or recovered from a slot
    the split never symbolised, carry no `%hi/%lo` for these, and the joined target must."""
    order = "big" if big_endian else "little"
    words = [int.from_bytes(raw[i:i + 4], order) for i in range(0, len(raw) - 3, 4)]
    found = []

    def address(hi, lo):
        low = lo & 0xFFFF
        return (hi & 0xFFFF) << 16 | low if low < 0x8000 else ((hi & 0xFFFF) << 16) - (0x10000 - low)

    for i, word in enumerate(words):
        if word >> 26 != 0x0F or not 0x8000 <= word & 0xFFFF < _RAM_END >> 16 or i * 4 in known:
            continue
        reg = word >> 16 & 31
        for j in range(i + 1, min(i + 7, len(words))):
            use = words[j]
            op = use >> 26
            if op in _LO_USERS and use >> 21 & 31 == reg and j * 4 not in known:
                at = address(word, use)
                if 0x80000000 <= at < _RAM_END:
                    found += [(i * 4, 5, at), (j * 4, 6, at)]
                break
            if op in (0x04, 0x05, 0x06, 0x07, 0x01, 0x02, 0x03) or (op == 0 and use & 0x3F in (8, 9)):
                # a branch or jump: only its delay slot, which runs with it, can still complete the pair
                slot = words[j + 1] if j + 1 < len(words) else 0
                if slot >> 26 in _LO_USERS and slot >> 21 & 31 == reg and (j + 1) * 4 not in known:
                    at = address(word, slot)
                    if 0x80000000 <= at < _RAM_END:
                        found += [(i * 4, 5, at), ((j + 1) * 4, 6, at)]
                break
            written = use >> 11 & 31 if op == 0 else use >> 16 & 31
            if written == reg and op not in (0x2B, 0x29, 0x28):
                break
    return found


def rom_print(fn, arch: str, big_endian: bool, label) -> Print:
    """Fingerprint of a ROM project's function, from its target bytes and the addresses its relocations fill in."""
    relocs = sorted((int(r[0]), int(r[1]), int(r[2])) for r in json.loads(fn["relocs"] or "[]") if len(r) >= 3)
    raw = fn["target"] or b""
    code = mask_relocs(raw, [Reloc(o, t, "", 0) for o, t, _ in relocs], arch, big_endian)
    alt = ""
    if arch.startswith("mips") and raw:
        extra = unrecorded_pairs(raw, {o for o, _, _ in relocs}, big_endian)
        if extra:
            layout = sorted([(o, t) for o, t, _ in relocs] + extra)
            alt = _key(mask_relocs(raw, [Reloc(o, t, "", 0) for o, t in layout], arch, big_endian), layout)
    return Print(_key(code, [(o, t) for o, t, _ in relocs]), [label(a) for _, _, a in relocs], len(fn["target"] or b""),
                 [a for _, _, a in relocs], raw_digest=_raw_digest(raw), alt_key=alt)


def rom_prints_rust(rows, arch_name: str, big_endian: bool, label) -> dict[int, Print] | None:
    """Run `decomp-mcp-gateway twins-prints` when available; return None on missing binary or error."""
    import subprocess

    from . import mcp_gateway

    exe = mcp_gateway.program()
    if exe is None:
        return None
    masks = {
        str(rtype): list(spec)
        for (a, rtype), spec in MASKS_BY_ARCH.items()
        if a == arch_name
    }
    payload = {
        "arch": arch_name,
        "big_endian": bool(big_endian),
        "masks": masks,
        "functions": [
            {
                "id": int(r["id"]),
                "target_hex": bytes(r["target"] or b"").hex(),
                "relocs": [
                    [int(x[0]), int(x[1]), int(x[2])]
                    for x in json.loads(r["relocs"] or "[]")
                    if len(x) >= 3
                ],
            }
            for r in rows
        ],
    }
    try:
        proc = subprocess.run(
            [str(exe), "twins-prints"],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        raw = json.loads(proc.stdout)
    except ValueError:
        return None
    out: dict[int, Print] = {}
    for item in raw.get("prints", ()):
        addrs = [int(a) for a in item["addrs"]]
        out[int(item["id"])] = Print(
            item["key"],
            [label(a) for a in addrs],
            int(item["size"]),
            addrs,
            raw_digest=item["raw_digest"],
            alt_key=item["alt_key"],
        )
    return out


def rom_renames(syms, source: str, a: Print, b: Print, a_name: str, b_name: str, syms_b=None) -> dict[str, str] | None:
    """renames() for a ROM project, where relocations are addresses: for each address a's code refers to, the
    name a's C writes for it (the nearest symbol at or below it that the C mentions: a struct whose field it is,
    an array whose element), and for b the same offset from b's address, by its name or its automatic one.
    `syms_b`: b's names when b is in another game (the same address there can be something else)."""
    import bisect

    words = set(re.findall(r"\b[A-Za-z_]\w*\b", source))
    out: dict[str, str] = {}
    if a_name != b_name:
        out[a_name] = b_name
    for in_a, in_b in zip(a.addrs, b.addrs):
        if in_a == in_b and syms_b is None:
            continue
        # A name the C writes for exactly this address that the symbol table doesn't hold (`extern u8 D_801C7469;`)
        # is its base: walking down to the nearest named symbol found the function itself, and a global both
        # look-alikes share then had to be both functions' names, so no mapping was made at all.
        auto = next((f"{prefix}{in_a:08X}" for prefix in ("D_", "func_") if f"{prefix}{in_a:08X}" in words), None)
        if auto is not None and (syms.by_addr.get(in_a) is None or syms.by_addr[in_a].name not in words):
            to = in_b
            other = (syms_b or syms).by_addr.get(to)
            name = other.name if other is not None else f"{auto.split('_')[0]}_{to:08X}"
            if out.setdefault(auto, name) != name:
                return None
            continue
        below = bisect.bisect_right(syms.starts, in_a) - 1
        base = None
        for k in range(below, max(-1, below - LABELS_BACK), -1):  # back to the symbol the C writes
            sym = syms.by_addr[syms.starts[k]]
            if in_a - sym.address > LABEL_REACH:
                break
            if sym.name in words:
                base = sym
                break
        if base is None:
            continue  # the C doesn't name it (a literal, a string it defines): the judge compares the values
        if base.name == a_name and 0 < in_a - base.address < a.size:
            continue  # a jump to the function's own body, not a name for the C to write
        to = in_b - (in_a - base.address)
        other = (syms_b or syms).by_addr.get(to)
        name = other.name if other is not None else f"D_{to:08X}"
        if out.setdefault(base.name, name) != name:
            return None
    return out


def renames(a: Print, b: Print, a_name: str, b_name: str) -> dict[str, str] | None:
    """What to rename in a's code for it to be b's: its own name, and every name a relocation of a refers to,
    to what the same relocation of b refers to. None when that can't be said in C (a name refers to two
    different things, or one side isn't a C name)."""
    out: dict[str, str] = {}
    if a_name != b_name:
        if not (IDENT.match(a_name) and IDENT.match(b_name)):
            return None
        out[a_name] = b_name
    for x, y in zip(a.refs, b.refs):
        if x == y:
            continue
        bx, _, ox = x.partition("+")
        by, _, oy = y.partition("+")
        if ox != oy:
            return None  # another field or element: the code differs, not just the names
        if bx.startswith(".") or by.startswith(".") or bx.startswith("@") or by.startswith("@"):
            continue  # a file's own data (literals, statics): the C writes the values, the judge compares them
        if not (IDENT.match(bx) and IDENT.match(by)):
            return None
        if out.setdefault(bx, by) != by:
            return None
    return out


def _declared(header_a: str, header_b: str, names: dict[str, str], a_name: str) -> str:
    """What a's header declares for a's names, declared for b's too (`extern Player g_player;` for D_80047000),
    unless b's header declares them already."""
    decls = []
    for old_name, new_name in names.items():
        if old_name == a_name or re.search(rf"\b{re.escape(new_name)}\b", header_b):
            continue
        line = next((ln.strip() for ln in header_a.splitlines() if re.search(rf"\b{re.escape(old_name)}\b", ln)
                     and ln.strip().endswith(";") and "{" not in ln and not ln.strip().startswith(("#", "//", "/*"))),
                    None)
        if line:
            decls.append(apply(line, {old_name: new_name}))
    return "\n".join(decls) + ("\n" if decls else "")


# One file-scope declaration of a name as a C object: `extern Unk D_x[];`, `extern u16 D_y;`, `extern u8 *D_z;`
_OBJECT_DECL = r"^[ \t]*extern[ \t]+(?P<type>[A-Za-z_][\w \t]*?[ \t*]+?){name}(?P<array>(?:\[[^\]\n]*\])?)[ \t]*;[ \t]*\n?"


def _merged(source: str, names: dict[str, str]) -> tuple[str, dict[str, str]]:
    """`source` and `names` for renames that make two of a donor's objects one of this function's.

    A donor that reads one record through `D_A` and its field through another symbol `D_B` can be a look-alike of a
    function that names one symbol for both: renaming `D_A` to `D_B` then declared `D_B` twice with two types and the
    transfer didn't build. The renamed-away name keeps its own type as a cast of the surviving symbol, which compiles
    to the same address."""
    declared = {}
    for old, new in names.items():
        found = re.search(_OBJECT_DECL.format(name=re.escape(old)), source, re.M)
        if found and old != new:
            declared.setdefault(new, []).append((old, found))
    casts = {}
    for new, olds in declared.items():
        kept = re.search(_OBJECT_DECL.format(name=re.escape(new)), source, re.M) if new not in names else None
        if kept is None:
            kept, olds = olds[0][1], olds[1:]
        for old, found in olds:
            kind = " ".join(found["type"].split())
            if (kind, found["array"]) == (" ".join(kept["type"].split()), kept["array"]):
                continue  # declared alike: C takes the repeated declaration
            if found["array"].count("[") > 1:
                continue
            casts[old] = f"(({kind} *) {new})" if found["array"] else f"(*({kind} *) &{new})"
    for old in casts:
        source = re.sub(_OBJECT_DECL.format(name=re.escape(old)), "", source, flags=re.M)
    return source, {**names, **casts}


def apply(source: str, names: dict[str, str]) -> str:
    """Rename identifiers in C source, all at once (so a -> b, b -> c doesn't make a into c)."""
    if not names:
        return source
    source, names = _merged(source, names)
    pattern = re.compile(r"\b(" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")\b")
    return pattern.sub(lambda m: names[m.group(1)], source)


def donor_c(header_a: str, header_b: str, names: dict[str, str], a_name: str, source: str) -> str:
    """A donor's C made into a look-alike's: its declarations that b's header lacks, then its C renamed. The Rust
    similarity worker builds it (`donor_source`, keeping each header indexed); Python does when it can't."""
    from .. import rust_similarity

    built = rust_similarity.donor_source(header_a, header_b, names, a_name, source)
    return built if built is not None else _declared(header_a, header_b, names, a_name) + apply(source, names)


def _file_compiler(console, fp, fn) -> str | None:
    """The compiler a project builds a function's source file with, where each file has its own (None: its build's)."""
    try:
        source = fp.unit(fn["unit"]).source
    except Exception:  # noqa: BLE001  a unit the project no longer has: no compiler to compare
        return None
    return console.file_compiler(fp, source) if source else None


@dataclass
class Job:
    state: str = "running"
    progress: dict = field(default_factory=lambda: {"phase": "Waiting for background CPU"})
    pairs: int = 0
    tried: int = 0
    matched: int = 0
    asm: int = 0  # hand-written assembly (twins of asm functions, code no compiler makes), out of agents' way
    autopilot: bool = False
    cross_job: str | None = None  # UI reconnects to an existing manual search without starting another.
    cross_candidates: int = 0
    cross_tried: int = 0
    cross_matched: int = 0
    started_at: float = field(default_factory=time.time)
    stop: threading.Event = field(default_factory=threading.Event)
    foreground: threading.Event = field(default_factory=threading.Event)
    ordered: threading.Event = field(default_factory=threading.Event)  # assembly set aside, claim order stored

    def promote(self):
        self.foreground.set()
        if self.progress.get('phase')=='Waiting for background CPU':
            self.progress={'phase':'Starting user-requested reusable-code search'}


def _ar_members(data: bytes) -> list[bytes]:
    if not data.startswith(b"!<arch>\n"):
        raise NetworkError("This is not an ar object archive")
    out, at = [], 8
    while at + 60 <= len(data):
        header = data[at:at + 60]
        if header[58:60] != b"`\n":
            raise NetworkError("The object archive has an invalid member header")
        try:
            size = int(header[48:58].strip())
        except ValueError:
            raise NetworkError("The object archive has an invalid member size") from None
        start, end = at + 60, at + 60 + size
        if end > len(data):
            raise NetworkError("The object archive ends inside a member")
        out.append(data[start:end])
        at = end + (size % 2)
    return out


_PRINTS_CACHE: OrderedDict[str, tuple[tuple, dict]] = OrderedDict()
_MAX_PRINTS_CACHE = 8
_PRINTS_CACHE_LOCK = threading.Lock()
MAX_PROJECT_PRINTS = 8


def _prints_cache_key(path: Path):
    st = path.stat()
    return st.st_mtime_ns, st.st_size


def _read_prints_cache(path: Path) -> dict:
    """An imported project's `twins.json`, parsed once per change of the file: it runs to megabytes in a big game, and
    the automatic reuse pass read it whole on every call, a busy thread's main cost while a Deep Permuter pass ran."""
    try:
        key = _prints_cache_key(path)
    except OSError:
        return {}
    path_key = str(path)
    with _PRINTS_CACHE_LOCK:
        hit = _PRINTS_CACHE.get(path_key)
        if hit is not None and hit[0] == key:
            _PRINTS_CACHE.move_to_end(path_key)
            return hit[1]
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    with _PRINTS_CACHE_LOCK:
        _PRINTS_CACHE[path_key] = (key, parsed)
        _PRINTS_CACHE.move_to_end(path_key)
        while len(_PRINTS_CACHE) > _MAX_PRINTS_CACHE:
            _PRINTS_CACHE.popitem(last=False)
    return parsed


def _remember_prints_cache(path: Path, cache: dict) -> None:
    try:
        key = _prints_cache_key(path)
    except OSError:
        return
    path_key = str(path)
    with _PRINTS_CACHE_LOCK:
        _PRINTS_CACHE[path_key] = (key, cache)
        _PRINTS_CACHE.move_to_end(path_key)
        while len(_PRINTS_CACHE) > _MAX_PRINTS_CACHE:
            _PRINTS_CACHE.popitem(last=False)


class Twins:
    """Per project: fingerprints (cached), and the work of trying matched code on its twins."""

    def __init__(self, net):
        self.net = net
        self._prints: OrderedDict[int, tuple[float, tuple | None, dict[int, Print]]] = OrderedDict()  # (when, ROM layout, prints)
        self._index_stamps: dict[int, tuple] = {}
        self._fork_keys: dict[int, tuple] = {}  # project id -> (version, (matched keys, other keys)): fork_keys
        self._donors = DonorIndex()  # what each game offers as look-alikes (suggestions)
        self._print_generations = defaultdict(int)
        self._index_lock = threading.Lock()  # full refresh and new matches cannot erase each other's rows
        self._lock = threading.Lock()
        self._queue: dict[int, set[int]] = defaultdict(set)  # project id -> newly matched functions to propagate
        self._busy: set[int] = set()
        self._trying: set[int] = set()  # functions a pass is trying now (a full pass and one after a match can overlap)
        self.manual_jobs: dict[str, Job] = {}
        self.jobs: dict[str, Job] = {}  # slug -> the full pass (the one the overview shows)

    # ------------------------------------------------------------------ fingerprints

    def prints(self, proj) -> dict[int, Print]:
        """function id -> fingerprint, for every function of the project (ROM: from the database, kept until a split
        or a cut changes the functions, as they took 0.7 s on GTA San Andreas every 10 minutes; fork: from the target
        objects, looked at again every 10 minutes and cached in the project's state folder by their modification
        times)."""
        # Indexing already holds the shared index lock. Looking the project up again can
        # synchronize progress and wait for a project lock whose owner needs this index
        # to record a restored match. Read the kind from the caller's project snapshot.
        fork = self.net.cfg(proj).get("kind") == "fork"
        if not fork and getattr(self.net.project_store(proj['id'])._local, 'in_tx', False):
            return self._build_rom_prints(proj)  # Never publish values from a transaction that may roll back.
        layout = None if fork else self.net.project_store(proj['id']).read_version('fingerprints', proj['id'])
        def build():
            return self._fork_prints(proj) if fork else self._rom_prints(proj)
        with self._lock:
            generation = self._print_generations[proj['id']]
        prints = self.net.project_store(proj['id']).read_cache.get(('twin-prints', proj['id']), (fork, layout, generation), build,
                                              ttl=FORK_PRINTS_TTL if fork else None)
        with self._lock:
            self._prints[proj['id']] = (time.time(), layout, prints)
            self._prints.move_to_end(proj['id'])
            while len(self._prints) > MAX_PROJECT_PRINTS:
                self._prints.popitem(last=False)
        return prints

    def prints_of(self, proj, ids) -> dict[int, Print]:
        """The fingerprints of a few of a project's functions, the same values `prints` has for them.

        A donor search needs a donor's fingerprints only for the functions it tries: one to fifteen of a ROM game's
        thousands (150 of 195,000 over the 84 donors of one game's pass). Reading them through `prints` decoded the
        donor's whole saved set each time, 1.2 MB for the median game and 6 MB for the largest, 331 MB over a home's
        235 ROM games, in every Autopilot worker. A ROM function's fingerprint depends only on its own bytes,
        relocations and the symbols they name, so these are made from the functions' rows instead. The whole set is
        used when it is already in memory, when many functions are asked for, and for an imported project (its
        fingerprints come from its objects)."""
        ids = list(dict.fromkeys(ids))
        pid = proj['id']
        if self.net.cfg(proj).get("kind") == "fork" or len(ids) > PRINTS_OF_LIMIT:
            whole = self.prints(proj)
            return {fid: whole[fid] for fid in ids if fid in whole}
        store = self.net.project_store(pid)
        if not getattr(store._local, 'in_tx', False):
            with self._lock:
                held = self._prints.get(pid)
            if held is not None and held[1] == store.read_version('fingerprints', pid):
                return {fid: held[2][fid] for fid in ids if fid in held[2]}
        if not ids:
            return {}
        cfg = self.net.cfg(proj)
        label = self.net.symbols(pid).label
        arch_name, big_endian = proj["arch"] or "mips", bool(cfg.get("big_endian", True))
        rows = store.all("SELECT id, target, relocs FROM functions WHERE project_id=? AND status!='asm' AND id IN ("
                         + ",".join("?" for _ in ids) + ")", pid, *ids)
        return {row["id"]: rom_print(row, arch_name, big_endian, label) for row in rows}

    def _rom_prints(self, proj) -> dict[int, Print]:
        from .view_snapshots import persistent
        revision = self.net.project_store(proj['id']).read_version('fingerprints', proj['id'])
        def build():
            return {str(fid): asdict(p) for fid, p in self._build_rom_prints(proj).items()}
        values = persistent(self.net.project_store(proj['id']), ('rom-fingerprints', proj['id']), (5, revision, self._print_generations[proj['id']]), build)
        return {int(fid): Print(**value) for fid, value in values.items()}

    def _build_rom_prints(self, proj) -> dict[int, Print]:
        cfg = self.net.cfg(proj)
        syms = self.net.symbols(proj["id"])
        from .maintenance import checkpoint
        rows = self.net.project_store(proj['id']).all(
            "SELECT id, target, relocs FROM functions WHERE project_id=? AND status!='asm'",
            proj["id"],
        )
        checkpoint()
        arch_name = proj["arch"] or "mips"
        big_endian = bool(cfg.get("big_endian", True))
        rust_out = rom_prints_rust(rows, arch_name, big_endian, syms.label)
        if rust_out is not None:
            return rust_out
        out = {}
        for row in rows:
            checkpoint()
            out[row["id"]] = rom_print(row, arch_name, big_endian, syms.label)
        return out

    def _fork_prints(self, proj, *, matched_only=False, function_ids=None, job=None) -> dict[int, Print]:
        from ..forks.project import STATE, ForkError, ForkProject

        fp = ForkProject(Path(proj["root"]))
        cache_path = fp.root / STATE / "twins.json"
        cache = dict(_read_prints_cache(cache_path))  # (a copy: this call adds units, others may be reading the same one)
        if cache.get("_v") != _CACHE_VERSION:
            cache = {"_v": _CACHE_VERSION}
        try:
            units = fp._config_entry()[2]  # once, not a stat of objdiff.json per unit
        except ForkError:
            units = {}
        from .metadata_rows import rows as metadata_rows
        rows = metadata_rows(self.net.project_store(proj['id']), ('id','name','unit','meta'), "SELECT id, name, unit, meta FROM functions WHERE project_id=?"
                                  + (" AND status='matched'" if matched_only else "")
                                  + (" AND id IN (SELECT value FROM json_each(?))" if function_ids is not None else "")
                                  + " ORDER BY id", proj["id"], *([json.dumps(function_ids)] if function_ids is not None else []))
        by_unit: dict[str, list] = defaultdict(list)
        for r in rows:
            by_unit[r["unit"]].append(r)
        out: dict[int, Print] = {}
        changed = False
        for index, (uname, urows) in enumerate(by_unit.items()):
            from .cross_game_progress import report
            from .free_candidates import exhausted
            if job is not None and (job.stop.is_set() or (hasattr(job,'reuse_limit') and exhausted(job))):
                break
            report(job, 'Reading imported target objects', game=proj['name'], function=uname,
                   done=index, total=len(by_unit))
            from .maintenance import checkpoint
            checkpoint()
            unit = units.get(uname)
            if unit is None or unit.target is None:
                continue
            try:
                mtime = unit.target.stat().st_mtime
            except OSError:
                continue
            entry = cache.get(uname)
            if not entry or entry.get("mtime") != mtime:
                try:
                    prints = object_prints(unit.target.read_bytes())
                except Exception:  # an object pyelftools can't read: no twins for it
                    prints = {}
                entry = {"mtime": mtime, "prints": {k: [p.key, p.refs, p.size, p.asm, p.name, p.prefix, p.layout, p.raw_digest] for k, p in prints.items()}}
                cache[uname] = entry
                changed = True
            for r in urows:
                sym = json.loads(r["meta"] or "{}").get("symbol") or r["name"].split("@")[0]
                p = entry["prints"].get(sym)
                if p:
                    out[r["id"]] = Print(p[0], p[1], p[2], asm=p[3], name=p[4], prefix=p[5], layout=p[6], raw_digest=p[7])
        if changed:
            try:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(json.dumps(cache), encoding="utf-8")
                _remember_prints_cache(cache_path, cache)
            except OSError:
                pass
        return out

    FORK_KEYS_VERSION = 1

    def fork_keys(self, proj) -> tuple[frozenset | None, frozenset | None] | None:
        """The fingerprints an imported project has: (of its matched functions, of the others), hand-written
        assembly left out. A side is None while one of its functions has no fingerprint yet (its object isn't
        built), and the whole is None when they can't be told now: the caller then reads the project as before.

        A donor search asked each imported donor for its fingerprints by reading its `twins.json` (megabytes: 120 MB
        over the 54 imported games of one home), its build's units and a stat of every target object (37,000), in
        every Autopilot worker and up to three times a pass (same code, shared code, unfinished code); only eight
        parsed files are kept. For most games 38 to 54 of those 54 donors share no fingerprint with the open
        functions at all. The keys are kept in the donor's own database (view_snapshots.persistent), so telling that
        costs one small read. They are read again when the donor's functions change (their name, unit, status or
        code: the `assembly_report` revision), when its build is configured again (objdiff.json), and once a day,
        which is when rebuilt target objects are noticed."""
        from .view_snapshots import persistent
        pid = proj['id']
        try:
            store = self.net.project_store(pid)
            try:
                st = (Path(proj['root']) / 'objdiff.json').stat()
                build = [st.st_mtime_ns, st.st_size]
            except (OSError, TypeError):
                build = None
            version = [_CACHE_VERSION, self.FORK_KEYS_VERSION, build, store.read_version('assembly_report', pid),
                       int(time.time() // 86400)]
            with self._lock:
                hit = self._fork_keys.get(pid)
            if hit is not None and hit[0] == version:
                return hit[1]

            def read():
                prints = self._fork_prints(proj)
                sides = {'matched': set(), 'other': set()}
                whole = {'matched': True, 'other': True}
                for row in store.all('SELECT id,status FROM functions WHERE project_id=?', pid):
                    side = 'matched' if row['status'] == 'matched' else 'other'
                    found = prints.get(row['id'])
                    if found is None:
                        whole[side] = False
                    elif not found.asm:
                        sides[side].add(found.key)
                return {side: sorted(keys) if whole[side] else None for side, keys in sides.items()}
            saved = persistent(store, ['fork-keys', pid], version, read)
            found = tuple(None if saved[side] is None else frozenset(saved[side]) for side in ('matched', 'other'))
        except (NetworkError, ReadPending, OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            return None
        with self._lock:
            self._fork_keys[pid] = (version, found)
        return found

    def fork_shares(self, other, keys, *, matched=True, others=False) -> bool:
        """Whether the imported project `other` may have a function with one of the fingerprints `keys`, among its
        matched functions and/or the others. False only when it is known to have none."""
        found = self.fork_keys(other)
        if found is None:
            return True
        return any(side is None or not side.isdisjoint(keys)
                   for side, asked in zip(found, (matched, others)) if asked)

    def forget(self, proj) -> None:
        with self._lock:
            self._prints.pop(proj["id"], None)
            self._fork_keys.pop(proj["id"], None)
            self._print_generations[proj['id']] += 1

    # ------------------------------------------------------------------ who's whose twin

    def pairs(self, proj, only: set[int] | None = None, min_size: int = 8) -> list[tuple[int, int]]:
        """(matched function, unmatched twin) pairs to try, the twins of `only` (newly matched ones) or all."""
        prints = self.prints(proj)
        rows = {r["id"]: r for r in self.net.project_store(proj['id']).all(
            "SELECT id, status FROM functions WHERE project_id=?", proj["id"])}
        groups: dict[str, list[int]] = defaultdict(list)
        for fid, p in prints.items():
            from .maintenance import checkpoint
            checkpoint()
            if p.size >= min_size:  # (a lone `blr` is everyone's twin, and its own easy match anyway)
                groups[p.key].append(fid)
        out = []
        for members in groups.values():
            matched = [f for f in members if rows.get(f) and rows[f]["status"] == "matched"]
            if not matched:
                continue
            if only is not None and not set(matched) & only:
                continue
            for f in members:
                if rows.get(f) and rows[f]["status"] == "open":
                    out.append((matched[0], f))
        return out

    def twin_of(self, proj, fid: int) -> int | None:
        """A matched twin of a function, for its brief."""
        prints = self.prints(proj)
        p = prints.get(fid)
        if p is None or p.size < 8:
            return None
        for other, q in prints.items():
            if other != fid and q.key == p.key:
                r = self.net.project_store(proj['id']).one("SELECT status FROM functions WHERE id=?", other)
                if r and r["status"] == "matched":
                    return other
        return None

    def update_boosts(self, proj, pending: bool = False) -> int:
        """Store the claim order twins give (functions.boost): for each group of identical unmatched functions, one
        gets the group's size - 1 (matching it matches the others), the others -1. `pending`: a pass is about to
        try matched code on its unmatched twins, which go last meanwhile (-1): they may be free in a minute.
        Returns how many groups."""
        prints = self.prints(proj)
        store = self.net.project_store(proj["id"])
        rows = {r["id"]: r for r in store.all(
            "SELECT id, status, name, boost FROM functions WHERE project_id=?", proj["id"])}
        groups: dict[str, list[int]] = defaultdict(list)
        for fid, p in prints.items():
            from .maintenance import checkpoint
            checkpoint()
            if p.size >= 8:
                groups[p.key].append(fid)
        updates = {}
        for members in groups.values():
            open_ = sorted(f for f in members if f in rows and rows[f]["status"] == "open")
            matched = [f for f in members if f in rows and rows[f]["status"] == "matched"]
            if matched:
                if pending:
                    updates.update(dict.fromkeys(open_, -1))
                elif not any(rows[f]["name"].startswith(_GENERATED) for f in matched):
                    # its twin's code didn't match by itself (a type or declaration this file lacks, mostly):
                    # an agent starts from it, shown in the brief, so these go first
                    updates.update(dict.fromkeys(open_, 1))
                continue
            if len(open_) < 2:
                continue
            updates[open_[0]] = len(open_) - 1
            updates.update(dict.fromkeys(open_[1:], -1))
        current = {fid: row["boost"] for fid, row in rows.items() if row["boost"]}
        # Reusing the same priorities needn't wait for a save or a judge holding the writer.
        if updates != current:
            with store.tx() as db:
                db.execute("UPDATE functions SET boost=0 WHERE project_id=? AND boost!=0", (proj["id"],))
                db.executemany("UPDATE functions SET boost=? WHERE id=?", [(boost, fid) for fid, boost in updates.items()])
        return sum(1 for boost in updates.values() if boost > 0)

    def set_aside_function_asm(self, proj, fn) -> str | None:
        """One open function whose code no compiler makes (Console.asm_reason: a boot stub with `addi`, a kernel
        entry...) is set aside as assembly now, so a deep search never spends its time on it: the project-wide pass
        only runs on its own schedule, and a project the user left idle may not have had it yet. Returns why, or None
        when the function stays open (or the user gave it back to the agents)."""
        row = self.net.project_store(proj['id']).one("SELECT * FROM functions WHERE id=? AND status='open'", fn['id'])
        if row is None or '"reopened"' in (row['meta'] or ''):
            return None
        if self.net.fork_slug(proj['slug']):
            why = getattr(self.prints(proj).get(row['id']), 'asm', '')
            return why if why and self.net.forks.mark_asm(row, reason=why) else None
        console = self.net.console(proj)
        code = row['target'] or b''
        why = console.asm_reason(code)
        if not why:  # (asm_reason already refuses an incomplete target: that is not evidence of assembly)
            return None
        meta = json.dumps({**json.loads(row['meta'] or '{}'), 'asm_code': why})
        with self.net.project_store(proj['id']).tx() as db:
            if not db.execute("UPDATE functions SET status='asm', meta=? WHERE id=? AND status='open' AND meta IS ?",
                              (meta, row['id'], row['meta'])).rowcount:
                return None
            db.execute("DELETE FROM claims WHERE function_id=?", (row['id'],))
        return why

    def set_aside_asm(self, proj) -> int:
        """Unmatched functions whose code no compiler makes (Console.asm_reason) get status 'asm': out of agents'
        way. Returns how many."""
        if not self.net.fork_slug(proj["slug"]):
            return self._set_aside_rom_asm(proj)
        prints = self.prints(proj)
        found = [fid for fid, p in prints.items() if p.asm]
        n = 0
        for at in range(0, len(found), SQL_CHUNK):
            chunk = found[at:at + SQL_CHUNK]
            for r in self.net.project_store(proj['id']).all(f"SELECT * FROM functions WHERE id IN ({','.join('?' * len(chunk))}) "
                                        "AND status='open'", *chunk):
                if '"reopened"' in (r["meta"] or ""):  # the user gave it back to the agents (Network.reopen)
                    continue
                n += self.net.forks.mark_asm(r, reason=prints[r["id"]].asm)
        return n

    def _set_aside_rom_asm(self, proj) -> int:
        """ROM projects: the console's asm_reason on each open function's code."""
        console = self.net.console(proj)
        from .boundary_review import refresh
        refresh(self.net,proj,console)
        # SDK code is SDK, not assembly (AGENTS.md): a routine whose identity is known is filed as that first, and
        # only what is left goes by `asm_reason`.
        from .sdk_assembly import discover_known
        discover_known(self.net, proj)
        marks = []
        for r in self.net.project_store(proj['id']).all("SELECT id, target, meta FROM functions WHERE project_id=? AND status='open'", proj["id"]):
            if '"reopened"' not in (r["meta"] or "") and (why := console.asm_reason(r["target"] or b"")):
                marks.append((r, json.dumps({**json.loads(r["meta"] or "{}"), "asm_code": why})))
        marked = 0
        if marks:
            with self.net.project_store(proj['id']).tx() as db:
                for row, meta in marks:
                    # The scanner can overlap claims, matches and operator edits.
                    changed = db.execute(
                        "UPDATE functions SET status='asm', meta=? WHERE id=? AND status='open' AND target IS ? AND meta IS ?",
                        (meta, row["id"], row["target"], row["meta"])).rowcount
                    if changed:
                        db.execute("DELETE FROM claims WHERE function_id=?", (row["id"],))
                        marked += 1
        return marked

    def visible_job(self, slug: str) -> Job | None:
        return self.manual_jobs.get(slug) or self.jobs.get(slug)

    def _full_running(self, slug: str) -> bool:
        return (job := self.visible_job(slug)) is not None and job.state == "running"

    def stop(self, slug: str) -> None:
        if (job := self.jobs.get(slug)) is not None and job.state == "running":
            job.stop.set()

    def promote(self, slug):
        """A deliberate click releases this project's existing pass from background pacing."""
        with self._lock:
            job=self.jobs.get(slug)
            if job is not None and job.state=='running':
                job.promote()

    def refresh(self, slug: str) -> Job | None:
        """Bring a project's twins up to date in the background (see full_pass). Runs when agents start."""
        with self._lock:
            if (job := self.visible_job(slug)) is not None and job.state == "running":
                return job
            if slug in self.net.links:
                return None
            job = Job()
            self.jobs[slug] = job  # Reserve once, before queuing background work.

        def work() -> None:
            from . import maintenance, workers
            workers.lower_priority()
            try:
                self._order_before_pass(slug, job)
                with maintenance.foreground(job.foreground), maintenance.slot(job.stop) as ready:
                    if not ready:
                        job.state = "done"
                        job.ordered.set()
                        return
                    # once after each update: what it knows
                    if self.net.recheck(slug, log=log.info, only_if_updated=True) is not None:
                        self.update_boosts(self.net.project_row(slug), pending=True)
                    self.full_pass(slug, job)
            except Exception as e:
                log.info("twins: %s: %s", slug, e)
                job.state = "done"
                job.ordered.set()
        threading.Thread(target=work, daemon=True, name=f"twins-{slug}").start()
        return job

    def full_pass(self, slug: str, job: Job | None = None, *, foreground=False, foreground_event=None, cancel=None) -> Job:
        """Hand-written assembly set aside, the claim order (agents claim in it from the start, not after the pass),
        matched code tried on every unmatched twin, the claim order again. One at a time per project: while one runs
        (agents started it, say), a second call waits for it."""
        from . import maintenance
        foreground=foreground or maintenance.is_foreground()
        with self._lock:
            if cancel is not None and cancel.is_set():
                return Job(state="stopped")
            running = self.jobs.get(slug)
            if running is None or running is not job:
                running = self.visible_job(slug)
            if running is not None and running.state == "running" and running is not job:
                job, mine = running, False
            else:
                job, mine = job or Job(), True
                if foreground_event is not None:job.foreground=foreground_event
                self.jobs[slug] = job
            if foreground or (foreground_event is not None and foreground_event.is_set()):job.promote()
        if not mine:
            while job.state == "running":
                if cancel is None:
                    time.sleep(.2)
                elif cancel.wait(.2):
                    return Job(state="stopped")
            return job
        if not job.ordered.is_set() and not job.stop.is_set():
            self._order_before_pass(slug, job)
        # Deduplicate before taking the global lane: waiting for an existing queued
        # pass while holding that lane would prevent its owner from ever starting.
        with maintenance.foreground(job.foreground), maintenance.slot(job.stop) as ready:
            if not ready:
                job.state = "done"
                job.ordered.set()
                return job
            from . import maintenance_tasks
            try:
                # In the permuter worker's process: these passes were half of the app's own CPU time
                return maintenance_tasks.full_pass(self, slug, job)
            except maintenance_tasks.Unavailable:
                with without_capture(job.autopilot):
                    return self._execute_full_pass(slug, job)

    def _order_before_pass(self, slug: str, job: Job) -> None:
        """Prepare this project's claim queue before joining the shared background lane."""
        try:
            self.order(slug, job)
        except Exception as error:  # the full pass tries again
            log.info("twins: ordering %s: %s", slug, error)
        job.progress = {"phase": "Waiting for background CPU"}

    def order(self, slug: str, job: Job) -> None:
        """Set assembly aside and store twin priorities (functions.boost) once per job."""
        if job.ordered.is_set():
            return
        from .cross_game_progress import report
        report(job, 'Putting functions in order')
        # Saved-file verification can be running for thousands of functions. Ordering uses the current
        # database snapshot and the background pass refreshes priorities after rechecking.
        proj = self.net.project_row(slug, sync=False)
        job.asm += self.set_aside_asm(proj)
        self.update_boosts(proj, pending=True)
        job.ordered.set()

    def _execute_full_pass(self, slug, job):
        from .cross_game_progress import report
        try:
            with self._lock:
                self.jobs[slug] = job
            if job.stop.is_set():
                return job
            self.order(slug, job)
            report(job, 'Preparing reusable-code search')
            proj = self.net.project_row(slug)
            if job.stop.is_set():
                return job
            self.run(slug, job, full_pass=True)
            if job.stop.is_set():
                return job
            from . import regional  # another release of this game first: its pairs are the surest donors
            if regional.linked(self.net, proj):
                report(job, "Trying the other release's code")
                job.matched += regional.transfer(self.net, slug, job)['matched']
            report(job, 'Searching other games and local SDKs')
            job.matched += self.across_games(slug, job)
            if job.stop.is_set():
                return job
            from . import free_candidates, named_donors, similar_phase

            free_candidates.budget(job, self.net.cascades.seconds, self.net.cascades.attempts)
            started = time.monotonic()
            report(job, 'Checking same-name source candidates')
            job.matched += named_donors.run(self, slug, job)
            report(job, 'Checking reusable source candidates')
            job.matched += free_candidates.run(self, slug, job)
            report(job, 'Checking similar matched functions')
            job.matched += similar_phase.run(self, slug, job)
            with self.net.project_store(slug).tx() as db:
                db.execute('INSERT INTO reuse_runs(project_id,attempts,matched,bytes,seconds,created_at) VALUES(?,?,?,?,?,?)',
                           (proj['id'], *similar_phase.totals(job), time.monotonic() - started, time.time()))
            report(job, 'Repairing near matches')
            job.matched += self.net.permuter.repair_pass(slug, job.stop).matched
            from .iterative_repairs import optional_phase
            report(job, 'Trying additional local repairs')
            job.matched += optional_phase(self, slug, job)
            report(job, 'Recovering shared function names')
            self.reuse_names(slug, job)
            from .sdk_names import name_functions
            name_functions(self.net, slug, job)
            self.update_boosts(self.net.project_row(slug))
        finally:
            job.ordered.set()
            if job.state == "running":  # (it failed before the pass)
                job.state = "stopped" if job.stop.is_set() else "done"
            self.net.cascades.wake()
        return job

    def source_for(self, proj, a, b, includes: bool = False, *, partial=False) -> str | None:
        """a's code made into b's (names swapped as their relocations say), or None if that can't be said.
        `includes`: (forks) bring a's file's includes along too."""
        prints = self.prints(proj)
        pa, pb = prints.get(a["id"]), prints.get(b["id"])
        if pa is None or pb is None or pa.key != pb.key:
            return None
        if self.net.fork_slug(proj["slug"]):
            names = self._fork_names(pa, pb, a, b)
            if names is None:
                return None
            return self.net.forks.twin_source(proj, a, b, names, includes)
        source = a["best_source"] if partial else a["matched_source"]
        if not source:
            return None
        names = rom_renames(self.net.symbols(proj["id"]), source, pa, pb, a["name"], b["name"])
        if names is None:
            return None
        header = self.net._context(proj["id"], b["unit"])["header"]
        return donor_c(header, header, names, a["name"], source)

    @staticmethod
    def _fork_names(pa: Print, pb: Print, a, b) -> dict[str, str] | None:
        meta_a, meta_b = json.loads(a["meta"] or "{}"), json.loads(b["meta"] or "{}")
        return renames(pa, pb, pa.name or meta_a.get("symbol") or a["name"], pb.name or meta_b.get("symbol") or b["name"])

    # ------------------------------------------------------------------ the work

    def deep_donor(self, proj, fn):
        """Prefer a matched twin, then a better saved C draft from this ROM."""
        if fn['status'] != 'open':
            return None
        # (like _deep_peers: an error report, the release repairs' job failed on ReadPending here)
        matched = patiently(lambda: self.twin_of(proj, fn['id']), what='the twin fingerprints')
        if matched is not None:
            return matched, False
        if not self.net.is_rom(proj) or self.net.fork_slug(proj['slug']):
            return None
        peers = self._deep_peers(proj, fn)
        eligible = [row for row in peers if row['has_source'] and row['best_score'] is not None and
                    (fn['best_score'] is None or row['best_score'] < fn['best_score'])]
        if eligible:
            return min(eligible, key=lambda row: (row['best_score'], row['id']))['id'], True
        return None

    def _deep_peers(self, proj, fn):
        # Deep searches and the autopilot ask from background work: they wait out another task's build of the prints
        # (error reports: a deep pass and a job failed on ReadPending).
        prints = patiently(lambda: self.prints(proj), what='the twin fingerprints')
        target = prints.get(fn['id'])
        if target is None or target.size < 8 or target.asm:
            return []
        ids = [fid for fid, candidate in prints.items() if fid != fn['id'] and candidate.key == target.key]
        if not ids:
            return []
        return self.net.project_store(proj['id']).all(
            "SELECT id,best_score,best_source IS NOT NULL AS has_source FROM functions WHERE project_id=? AND status='open' "
            "AND gone_mark IS NULL AND id IN (SELECT value FROM json_each(?))", proj['id'], json.dumps(ids))

    def has_open_deep_twin(self, proj, fn):
        return self.net.is_rom(proj) and not self.net.fork_slug(proj['slug']) and bool(self._deep_peers(proj, fn))

    def try_improved_deep_twin(self, agent, proj, donor):
        """Give one worse twin the improved ROM draft through its own judge."""
        if donor['status'] != 'open' or donor['best_score'] is None or not self.net.is_rom(proj):
            return 'skip'
        try:
            peers = self._deep_peers(proj, donor)
        except ReadPending:
            return 'skip'  # the twins are still being prepared: an optional rejudge, never the deep search's failure
        for peer in peers:
            if peer['best_score'] is None or peer['best_score'] > donor['best_score']:
                outcome = self.try_pair(agent, proj, donor['id'], peer['id'], partial=True)
                if outcome not in ('skip', 'known'):
                    return outcome
        return 'skip'

    def try_pair(self, agent, proj, a_id: int, b_id: int, *, partial=False) -> str:
        """Try saved code on an identical target through its own judge."""
        store = self.net.project_store(proj['id'])
        a = store.one("SELECT * FROM functions WHERE id=?", a_id)
        b = store.one("SELECT * FROM functions WHERE id=?", b_id)
        if (a is None or b is None or a["project_id"] != proj['id'] or b["project_id"] != proj['id']
                or a['gone_mark'] is not None or b['gone_mark'] is not None or b["status"] != "open"):
            return "skip"
        if partial:
            if (not self.net.is_rom(proj) or self.net.fork_slug(proj['slug']) or a['status'] != 'open'
                    or a['best_score'] is None or (b['best_score'] is not None and a['best_score'] >= b['best_score'])):
                return "skip"
        elif a["status"] != "matched":
            return "skip"
        from .boundary_repairs import blocked
        if b_id in blocked(self.net, proj) or store.one("SELECT 1 FROM claims WHERE function_id=?", b_id):
            return "skip"  # A claimed function can still see its twin in the brief.
        with self._lock:
            if b_id in self._trying:
                return "skip"
            self._trying.add(b_id)
        try:
            return self._try_pair(agent, proj, a, b, partial=True) if partial else self._try_pair(agent, proj, a, b)
        finally:
            with self._lock:
                self._trying.discard(b_id)

    @staticmethod
    def _miss_key(source: str) -> str:
        return hashlib.sha1(source.encode("utf-8", "replace")).hexdigest()[:20]

    def _missed(self, b_id: int, source: str, *, project_id=None) -> bool:
        store = self.net.project_store(project_id) if project_id is not None else self.net.store
        return store.one("SELECT 1 FROM twin_misses WHERE function_id=? AND source_hash=? AND at > ?",
                                  b_id, self._miss_key(source), time.time() - MISS_TTL) is not None

    def known_miss(self, proj, a_id: int, b_id: int) -> bool:
        """Whether a's code was tried on b, as it is now, and didn't match (see MISS_TTL)."""
        a = self.net.project_store(proj['id']).one("SELECT * FROM functions WHERE id=?", a_id)
        b = self.net.project_store(proj['id']).one("SELECT * FROM functions WHERE id=?", b_id)
        if a is None or b is None:
            return False
        try:
            source = self.source_for(proj, a, b)
        except (NetworkError, OSError, ValueError):
            return False
        return bool(source) and self._missed(b_id, self._keyed(proj, a, b, source), project_id=proj['id'])

    def donor_profile(self, proj, a, b) -> dict | None:
        """a's compiler profile, when its own game builds it otherwise than b (a per-function `-O1` beside the
        default, an SN build): its twin's C is tried with it too, and an exact match makes it b's
        (lookalike_profiles.py)."""
        if not self.net.is_rom(proj) or self.net.fork_slug(proj['slug']) or b['rom_offset'] is None:
            return None
        cfg = self.net.cfg(proj)
        theirs, mine = compiler_for(cfg, a['vram'], a), compiler_for(cfg, b['vram'], b)
        if theirs.get('cmd') or mine.get('cmd') or all(theirs.get(k) == mine.get(k) for k in ('toolchain', 'flags')):
            return None
        return {'toolchain': theirs['toolchain'], 'flags': list(theirs.get('flags', []))}

    def _keyed(self, proj, a, b, source: str) -> str:
        """What a miss is remembered by: a's code, and a's profile when it is tried too (a miss cached before
        that was tried with b's profile only, so it is no reason to skip the pair)."""
        profile = self.donor_profile(proj, a, b)
        return source if profile is None else source + '\n/* also with ' + json.dumps(profile, sort_keys=True) + ' */'

    def _refresh_overlay_metadata(self, proj, job):
        cfg = self.net.cfg(proj)
        banks = cfg.get('donor_overlays')
        if not banks:
            return
        from .cross_game_progress import report

        report(job, 'Checking overlay loader records')
        store = self.net.project_store(proj['id'])
        rows = {row['id']: row for row in store.all(
            "SELECT id,meta,target,rom_offset FROM functions WHERE project_id=? AND status='open' AND rom_offset IS NOT NULL",
            proj['id'])}
        if job.stop.is_set() or not rows:
            return
        image, _ = self.net._rom(proj)
        updates = self.net.console(proj).overlay_metadata_updates(image, cfg, rows.values())
        changes = []
        for fid, meta in updates:
            if job.stop.is_set():
                return
            row = rows[fid]
            changes.append((meta, fid, row['meta'], row['target'], row['rom_offset']))
        if changes and not job.stop.is_set():
            with store.tx() as db:
                db.executemany("UPDATE functions SET meta=? WHERE id=? AND meta IS ? AND target=? AND rom_offset=? AND status='open' "
                               "AND NOT EXISTS (SELECT 1 FROM claims WHERE function_id=functions.id AND expires_at>?)",
                               [(*change, time.time()) for change in changes])
            self.net.bump_generation(proj['id'])

    def across_games(self, slug: str, job: Job | None = None) -> int:
        """Matched code from the user's other games, tried on this game's identical functions: libraries (an SDK's,
        a compiler's runtime, middleware) come in the same code from one game to the next, built by the same
        compiler. Same kind of processor, code identical once addresses are masked; compiler agreement ranks donors first; the
        names swapped as each game's relocations say; the judge decides. Better partial donors are tried
        afterwards through the same destination judge. Returns matches only, never partial improvements."""
        proj = self.net.project_row(slug)
        fork = bool(self.net.fork_slug(slug))
        from . import shared_reuse
        from .cross_game_progress import report
        if job is not None and job.stop.is_set():
            return 0
        if not fork and getattr(job, 'cross_exhaustive', False) and slug not in self.net.links:
            self._refresh_overlay_metadata(proj, job)
        report(job, 'Reading the local verified-match library')
        others = list(shared_reuse.compatible(self.net, proj, donor_slug=getattr(job, 'donor_slug', '') or None))
        archived = self.net.match_library.reuse(self, proj, job) if hasattr(self.net, "match_library") else 0
        if fork:
            matched = archived
            mine = patiently(lambda: self.prints(proj), what='the twin fingerprints')  # (an error report: ReadPending)
            wanted = defaultdict(list)
            for row in self.net.project_store(slug).all("SELECT id FROM functions WHERE project_id=? AND status='open'", proj["id"]):
                target = mine.get(row["id"])
                if target and not target.asm and target.size >= ACROSS_MIN_BYTES:
                    wanted[target.key].append(row["id"])
            from .partial_reuse import run as reuse_partial
            partial_state = {'tried':0}
            from .free_candidates import exhausted
            for other in others:
                if job is not None and (job.stop.is_set() or (hasattr(job,'reuse_limit') and exhausted(job))):return matched
                snapshot=shared_reuse.discover(self,proj,job=job,donors=[other],matched_only=True)
                matched += shared_reuse.transfer(self, proj, job, snapshot=snapshot, donors=[other], refresh=False)
            if job is None or not job.stop.is_set():
                shared_reuse.discover(self, proj, job=job, donors=others, matched_only=True)
            for other in others:
                if job is not None and (job.stop.is_set() or (hasattr(job,'reuse_limit') and exhausted(job))):return matched
                matched+=reuse_partial(self,proj,wanted,mine,job,projects=[other],budget_state=partial_state)
            return matched
        if not (fork or self.net.is_rom(proj)) or (slug in self.net.links and not getattr(job, 'cross_exhaustive', False)):
            return 0
        from .free_candidates import exhausted
        bounded = job is not None and hasattr(job, 'reuse_limit')
        mine = patiently(lambda: self.prints(proj), what='the twin fingerprints')
        wanted: dict[str, list[int]] = defaultdict(list)
        for r in self.net.project_store(slug).all("SELECT id FROM functions WHERE project_id=? AND status='open'", proj["id"]):
            p = mine.get(r["id"])
            if p is not None and not p.asm and p.size >= transfer_min_bytes(job):
                wanted[p.key].append(r["id"])
        if not wanted:
            return archived
        from .cross_game_progress import report
        matched = archived
        from .partial_reuse import run as reuse_partial
        partial_state = {'tried':0}
        agent, _ = self.net.local_agent("autopilot")
        from contextlib import nullcontext
        borrowed = getattr(self.net, 'borrowed_project', lambda pid: nullcontext())
        for other in others:
            if job is not None and (job.stop.is_set() or (bounded and exhausted(job))):
                return matched
            report(job, 'Searching donor project', game=other['name'])
            # Borrowed: a donor that was closed is closed again once searched. This search runs after every
            # match and kept all of a home's projects open (project_files.Files.borrowed).
            try:
                with borrowed(other['id']):
                    matched += self._search_donor(agent, proj, other, wanted, mine, job)
            except (NetworkError, OSError, ValueError):
                log.exception("twins: donor %s for %s", other['slug'], slug)
        for other in others:
            if job is not None and (job.stop.is_set() or (bounded and exhausted(job))):return matched
            report(job,'Checking unfinished donor candidates',game=other['name'])
            with borrowed(other['id']):
                matched+=reuse_partial(self,proj,wanted,mine,job,projects=[other],budget_state=partial_state)
        if job is None or not job.stop.is_set():
            shared_reuse.discover(self, proj, job=job, donors=others, matched_only=True)
        return matched

    def _search_donor(self, agent, proj, other, wanted, mine, job) -> int:
        # Verified donors in every game get priority over unfinished C.
        # Discovery and partial reuse run only after the exact pass.
        if not self.net.is_rom(other):
            return self._fork_to_rom(agent, proj, other, wanted, mine, job)
        # A peek: a donor with no verified C stays closed (this opened every ROM project of a home).
        if not self.net.peek_project(other['id'], "SELECT 1 AS any FROM functions WHERE project_id=? AND status='matched' "
                                     "AND matched_source IS NOT NULL LIMIT 1", other['id']):
            return 0
        self.index_project(other)
        return self._rom_to_rom(agent, proj, other, wanted, mine, job)

    def _rom_to_rom(self, agent, proj, other, wanted, mine, job):
        from .free_candidates import exhausted
        bounded = job is not None and hasattr(job, 'reuse_limit')
        cfg = self.net.cfg(proj)
        matched = 0
        sources = []
        keys = list(wanted)
        for at in range(0, len(keys), SQL_CHUNK):
            part = keys[at:at + SQL_CHUNK]
            sources += getattr(self.net, 'peek_project_rows', lambda pid, sql, *a: self.net.project_store(pid).all(sql, *a))(other['id'],
                "SELECT i.*, f.name, f.vram, f.matched_source FROM cross_game_index i "
                "JOIN functions f ON f.id=i.function_id AND f.status='matched' "
                "WHERE i.project_id = ? AND i.fingerprint IN (" + ",".join("?" for _ in part) + ")",
                other["id"], *part)
        if not sources:
            return 0
        store = self.net.project_store(proj["id"])
        # Only fingerprints actually present in this donor need compiler ranks.
        shared_keys = dict.fromkeys(a["fingerprint"] for a in sources)
        ids = [i for key in shared_keys for i in wanted[key]]
        destinations = {}
        for at in range(0, len(ids), SQL_CHUNK):
            part = ids[at:at + SQL_CHUNK]
            destinations.update((r["id"], r) for r in store.all(
                "SELECT id,name,vram,rom_offset FROM functions WHERE id IN (" + ",".join("?" for _ in part) + ")", *part))
        own = lambda b_id: (self._compiler_key(compiler_for(cfg, destinations[b_id]["vram"], destinations[b_id]))
                            if b_id in destinations else None)
        prefer_own_compilers(sources, {key: wanted[key] for key in shared_keys}, own)
        source_prints = self.prints_of(other, [a["function_id"] for a in sources])  # not the donor's whole set
        source_symbols = self.net.symbols(other["id"])
        target_symbols = self.net.symbols(proj["id"])
        header = self.net._context(other["id"])["header"]
        from .cross_fanout import Fanout
        with Fanout(job, purpose='Cross-game same-code trials', project=proj['slug']) as fanout:
            for a in sources:
                if fanout.stopped():
                    break
                pa = source_prints.get(a["function_id"])
                if pa is None:
                    continue
                for b_id in wanted.get(a["fingerprint"], []):
                    if bounded and exhausted(job):
                        break
                    fanout.submit(b_id, functools.partial(self._rom_trial, agent, proj, other, a, pa, b_id, mine,
                                                          source_symbols, target_symbols, header, job, fanout))
                else:
                    continue
                break
        return matched + fanout.matched

    def _rom_trial(self, agent, proj, other, a, pa, b_id, mine, source_symbols, target_symbols, header, job, fanout=None):
        """One same-code candidate from a ROM donor on one function; 1 if it matched."""
        from .cross_fanout import count
        from .cross_game_progress import report
        from .free_candidates import exhausted
        bounded = job is not None and hasattr(job, 'reuse_limit')
        if (job is not None and job.stop.is_set()) or (bounded and exhausted(job)):
            return 0
        b = self.net.project_store(proj['id']).one("SELECT * FROM functions WHERE id=? AND status='open'", b_id)
        if b is None or self.net.project_store(proj['id']).one("SELECT 1 FROM claims WHERE function_id=?", b_id):
            return 0
        count(job, cross_candidates=1)
        names = rom_renames(source_symbols, a["matched_source"] or "", pa, mine[b_id],
                            a["name"], b["name"], target_symbols)
        if names is None or not a["matched_source"]:
            return 0
        header_b = self.net._context(proj["id"], b["unit"])["header"]
        source = donor_c(header, header_b, names, a["name"], a["matched_source"])
        if self._missed(b_id, source, project_id=proj['id']):
            return 0
        count(job, cross_tried=1, **({'reuse_attempts': 1} if bounded else {}))
        report(job, 'Compiling candidate', game=other['name'], function=b['name'], donor=a['name'])
        outcome, why = self._attempt_twin(agent, proj, a, b, source, origin=f" in {other['name']}", mapping=names)
        now = time.time()
        attempt_row = (proj["id"], b_id, other["id"], a["function_id"], outcome, why[:WHY_CHARS], now)
        miss_row = (b_id, self._miss_key(source), proj["id"], now, why) if outcome == "miss" else None
        if fanout is not None:
            fanout.record_attempt(self.net.project_store(proj['id']), attempt_row, miss_row)
        else:
            with self.net.project_store(proj['id']).tx() as db:
                db.execute("INSERT INTO cross_game_attempts(project_id,function_id,source_project_id,"
                           "source_function_id,outcome,reason,created_at) VALUES(?,?,?,?,?,?,?)", attempt_row)
                if miss_row is not None:
                    db.execute("INSERT OR REPLACE INTO twin_misses(function_id, source_hash, project_id, at, why) "
                               "VALUES(?,?,?,?,?)", miss_row)
        if outcome != "match":
            return 0
        count(job, cross_matched=1, **({'reuse_matched': 1, 'reuse_bytes': b["size"]} if bounded else {}))
        log.info("twins: %s matched from %s in %s", b["name"], a["name"], other["slug"])
        return 1

    @staticmethod
    def _compiler_key(compiler: dict) -> str:
        return json.dumps(compiler, sort_keys=True, separators=(",", ":"))

    def index_project(self, proj) -> int:
        """Refresh the persistent library from verified ROM C; reopened or resplit functions leave the index."""
        if not self.net.is_rom(proj):
            return 0
        with self._index_lock:
            return self._index_project(proj)

    INDEX_WRITE_BATCH = 200

    def _apply_index_changes(self, project_id: int, deletes: list[int], upserts: list[tuple], *,
                             batch_size: int = INDEX_WRITE_BATCH) -> int:
        if not deletes and not upserts:
            return 0
        batch_size = max(1, batch_size)
        store = self.net.project_store(project_id)
        if len(deletes) + len(upserts) <= batch_size:
            with store.tx() as db:
                if deletes:
                    db.executemany("DELETE FROM cross_game_index WHERE function_id=?", [(fid,) for fid in deletes])
                if upserts:
                    db.executemany("INSERT OR REPLACE INTO cross_game_index VALUES(?,?,?,?,?,?)", upserts)
            return len(deletes) + len(upserts)
        written = 0
        for start in range(0, len(deletes), batch_size):
            chunk = deletes[start:start + batch_size]
            with store.tx() as db:
                db.executemany("DELETE FROM cross_game_index WHERE function_id=?", [(fid,) for fid in chunk])
            written += len(chunk)
        for start in range(0, len(upserts), batch_size):
            chunk = upserts[start:start + batch_size]
            with store.tx() as db:
                db.executemany("INSERT OR REPLACE INTO cross_game_index VALUES(?,?,?,?,?,?)", chunk)
            written += len(chunk)
        return written

    INDEX_STAMP = 'cross-game-index-stamp'

    def _index_project(self, proj, *, batch_size: int = INDEX_WRITE_BATCH) -> int:
        cfg = self.net.cfg(proj)
        # These predicates need presence, not source text. The detail view would
        # decompress every matched body just to count/reindex metadata.
        # Peeked, and the stamp kept in the project: every donor search after a match refreshed each donor's
        # index, which opened all of a home's projects after each start and kept them open
        # (project_files.close_cold). A donor whose index is current now stays closed.
        peek = getattr(self.net, 'peek_project', None)
        pid = proj['id']
        read = (lambda sql, *a: peek(pid, sql, *a)) if peek else (lambda sql, *a: self.net.project_store(pid).one(sql, *a))
        counts = read("SELECT COUNT(*) AS n,MAX(matched_at) AS latest FROM main.functions "
                      "WHERE project_id=? AND status='matched' AND matched_source IS NOT NULL", pid)
        stamp = (self.net._layout_key(proj), self._compiler_key(cfg["compiler"]),
                 self._compiler_key({"ranges": cfg.get("compiler_ranges") or [],'functions':cfg.get('function_compilers') or {}}), counts["n"], counts["latest"])
        if self._index_stamps.get(pid) == stamp:
            return counts["n"]
        saved = read("SELECT value FROM settings WHERE key=?", self.INDEX_STAMP)
        if saved and saved['value'] == repr(stamp):
            self._index_stamps[pid] = stamp
            return counts["n"]
        store = self.net.project_store(pid)
        prints = patiently(lambda: self.prints(proj), what='the twin fingerprints')
        rows = store.all("SELECT id,name,vram,rom_offset,matched_at FROM main.functions WHERE project_id=? AND status='matched' "
                         "AND matched_source IS NOT NULL", proj["id"])
        desired = {
            r["id"]: (r["id"], proj["id"], prints[r["id"]].key,
                      self._compiler_key(compiler_for(cfg, r["vram"], r)), prints[r["id"]].size,
                      float(r["matched_at"] or 0))
            for r in rows if r["id"] in prints and not prints[r["id"]].asm
        }
        existing = {
            r["function_id"]: (r["function_id"], r["project_id"], r["fingerprint"], r["compiler"], r["size"], float(r["matched_at"]))
            for r in store.all("SELECT function_id,project_id,fingerprint,compiler,size,matched_at FROM cross_game_index WHERE project_id=?", proj["id"])
        }
        deletes = [fid for fid in existing if fid not in desired]
        upserts = [entry for fid, entry in desired.items() if existing.get(fid) != entry]
        self._apply_index_changes(proj["id"], deletes, upserts, batch_size=batch_size)
        self._index_stamps[proj["id"]] = stamp
        with store.tx() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (self.INDEX_STAMP, repr(stamp)))
        return len(desired)

    def index_function(self, proj, fid: int) -> None:
        self.index_functions(proj, (fid,))

    def index_functions(self, proj, fids, *, batch_size: int = INDEX_WRITE_BATCH) -> int:
        for snapshot in getattr(self, "_shared_discovery", {}).values():
            snapshot["at"] = 0  # new evidence is visible in the next bounded discovery pass
        if not self.net.is_rom(proj):
            return 0
        with self._index_lock:
            try:
                return self._index_functions(proj, fids, batch_size=batch_size)
            except sqlite3.OperationalError as error:
                if getattr(error,'sqlite_errorcode',0) & 255 not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):
                    raise
                # The exact match already committed. This derived index is rebuilt by
                # index_project before its next use; contention must not report a lost match.
                self._index_stamps.pop(proj['id'],None)  # the match changed the counts: the saved stamp is stale too
                log.info('twins: index refresh deferred for %s while the database is busy',proj['slug'])
                return 0

    def clear_index(self, project_id: int) -> None:
        """An import replaced the function layout; discard signatures before they can be suggested."""
        with self._index_lock, self.net.project_store(project_id).tx() as db:
            db.execute("DELETE FROM cross_game_index WHERE project_id=?", (project_id,))
            db.execute("DELETE FROM settings WHERE key=?", (self.INDEX_STAMP,))
            self._index_stamps.pop(project_id, None)

    def _index_function(self, proj, fid: int) -> None:
        self._index_functions(proj, (fid,))

    def _index_functions(self, proj, fids, *, batch_size: int = INDEX_WRITE_BATCH) -> int:
        unique_fids = list(dict.fromkeys(fids))
        if not unique_fids:
            return 0
        batch_size = max(1, batch_size)
        store = self.net.project_store(proj['id'])
        # the autopilot's worker indexes each match as it lands (an error report: it failed on ReadPending)
        prints = patiently(lambda: self.prints(proj), what='the twin fingerprints')
        cfg = self.net.cfg(proj)
        rows = {}
        existing = {}
        for start in range(0, len(unique_fids), batch_size):
            chunk_json = json.dumps(unique_fids[start:start + batch_size])
            for r in store.all(
                "SELECT id,name,vram,rom_offset,matched_at,status,"
                "CASE WHEN matched_source IS NOT NULL AND matched_source != '' THEN 1 ELSE 0 END AS has_source "
                "FROM main.functions WHERE id IN (SELECT value FROM json_each(?))",
                chunk_json,
            ):
                rows[r["id"]] = r
            for r in store.all(
                "SELECT function_id,project_id,fingerprint,compiler,size,matched_at "
                "FROM cross_game_index WHERE function_id IN (SELECT value FROM json_each(?))",
                chunk_json,
            ):
                existing[r["function_id"]] = (
                    r["function_id"], r["project_id"], r["fingerprint"], r["compiler"], r["size"], float(r["matched_at"])
                )
        deletes = []
        upserts = []
        has_compiler = bool(cfg.get("compiler"))
        for fid in unique_fids:
            row = rows.get(fid)
            p = prints.get(fid)
            if row is None or row["status"] != "matched" or not row["has_source"] or p is None or p.asm or not has_compiler:
                if fid in existing:
                    deletes.append(fid)
            else:
                entry = (fid, proj["id"], p.key,
                         self._compiler_key(compiler_for(cfg, row["vram"], row)), p.size,
                         float(row["matched_at"] or 0))
                if existing.get(fid) != entry:
                    upserts.append(entry)
        return self._apply_index_changes(proj["id"], deletes, upserts, batch_size=batch_size)

    def cross_game_results(self, slug: str, *, all_matches=False) -> dict:
        """What exact transfers tried, including failures and where accepted C came from."""
        proj = self.net.project_row(slug)
        store = self.net.project_store(proj['id'])
        catalog = {r['id']:dict(r) for r in self.net.store.all('SELECT id,slug,name FROM projects')}
        donors = {}
        def attempts(outcome=None):
            rows = store.all("SELECT a.outcome,a.reason,a.created_at,f.name AS target,a.source_project_id,a.source_function_id "
                             "FROM cross_game_attempts a JOIN functions f ON f.id=a.function_id WHERE a.project_id=? "
                             + ('AND a.outcome=? ' if outcome else '') + 'ORDER BY a.id DESC'
                             + ('' if outcome and all_matches else ' LIMIT 30'),
                             proj['id'], *((outcome,) if outcome else ()))
            result = []
            for row in rows:
                pid, fid = row['source_project_id'], row['source_function_id']
                if (pid, fid) not in donors:
                    project = catalog.get(pid)
                    source = None
                    if project:
                        # A peek, not project_store: opening each donor's database (14 games on one N64 project's page,
                        # 10-70 s each after a restart) held the page's four request workers for minutes. The game's
                        # name and slug are the catalog's.
                        try:
                            source = self.net.peek_project(pid, 'SELECT name FROM functions WHERE id=? AND project_id=?', fid, pid)
                        except (OSError, ValueError, sqlite3.Error):
                            source = None
                    donors[pid, fid] = {'source':source['name'] if source else 'Removed function',
                                       'game':project['name'] if project else 'Removed project',
                                       'source_slug':project['slug'] if project else ''}
                result.append({k:row[k] for k in ('outcome','reason','created_at','target')} | donors[pid, fid])
            return result
        rows, matches = attempts(), attempts('match')
        counts = store.all('SELECT outcome,COUNT(*) n FROM cross_game_attempts WHERE project_id=? GROUP BY outcome', proj['id'])
        slugs = {r['slug'] for r in catalog.values()}
        def archived_rows(matched=False):
            rows = store.all("SELECT a.outcome,a.reason,a.created_at,f.name AS target,a.source_name AS source,"
                             "a.source_game AS game,a.source_slug FROM library_transfers a JOIN functions f ON f.id=a.function_id "
                             'WHERE a.project_id=? ' + ("AND a.outcome='match' " if matched else '') + 'ORDER BY a.id DESC' + ('' if matched and all_matches else ' LIMIT 30'), proj['id'])
            return [dict(row) | {'source_slug':row['source_slug'] if row['source_slug'] in slugs else ''} for row in rows]
        archived, archived_matches = archived_rows(), archived_rows(True)
        totals={r['outcome']:r['n'] for r in counts}
        for r in store.all('SELECT outcome,COUNT(*) n FROM library_transfers WHERE project_id=? GROUP BY outcome',proj['id']):
            totals[r['outcome']]=totals.get(r['outcome'],0)+r['n']
        recent=sorted([dict(r) for r in [*rows,*archived]],key=lambda r:r['created_at'],reverse=True)[:30]
        verified=sorted([dict(r) for r in [*matches,*archived_matches]],key=lambda r:r['created_at'],reverse=True)
        if not all_matches: verified = verified[:30]
        from .shared_reuse import summary
        out = {'counts':totals,'recent':recent,'matches':verified,'discovery':summary(self,proj),
               'compiler_leads': attempts('compiler') if totals.get('compiler') else []}
        if all_matches:  # the results drawer, not the overview's polling: what each similar-code step has done
            from .similar_matches import step_report
            out['similar_steps'] = step_report(self.net, proj)
        return out

    def suggestions(self, slug: str, function: str, limit: int = 5) -> list[dict]:
        """Read-only cross-game and local SDK name hints. Similar code is a lead, never a verified match."""
        proj = self.net.project_row(slug)
        from .matched_context import reference_hints
        from .shared_reuse import hints
        if self.net.fork_slug(slug):
            return reference_hints(self.net, hints(self, proj, function, limit))
        def finish(items):
            from .shared_reuse import hints as shared_hints
            merged = {}
            for hint in [*shared_hints(self, proj, function, limit), *items]:
                merged.setdefault((hint["name"], hint["game"]), hint)
            return reference_hints(self.net, list(merged.values())[:limit])

        fn = self.net._function(function, slug)
        target = self.prints(proj).get(fn["id"])
        if target is None or target.size < ACROSS_MIN_BYTES:
            return []
        compiler = self._compiler_key(compiler_for(self.net.cfg(proj), fn["vram"], fn))
        from .shared_reuse import compatible
        projects = list(compatible(self.net, proj))
        # Peeked: an agent's brief asks this of every compatible game, and opening each kept all of a home's
        # projects open (project_files.close_cold).
        rows_of = getattr(self.net, 'peek_project_rows', None)
        peek = rows_of or (lambda pid, sql, *a: self.net.project_store(pid).all(sql, *a))
        # A few small rows from each game, kept until that game's database changes: asked afresh, the 300 projects
        # of a busy home made each brief ~1,000 reads.
        small = ((lambda pid, sql, *a: rows_of(pid, sql, *a, remember=True)) if rows_of is not None else peek)

        from .shared_reuse import DONOR_AGE
        recent = ((lambda pid, sql, *a: rows_of(pid, sql, *a, remember=True, max_age=DONOR_AGE)) if rows_of is not None
                  else peek)

        def revisions(pid):
            # (up to DONOR_AGE old, like the donor list itself: shared_reuse.DONOR_AGE)
            found = {r['kind']: r['revision'] for r in recent(pid, 'SELECT kind,revision FROM read_revisions WHERE kind IN '
                                                                 "('reuse_index','fingerprints','matched_evidence','project_list')")}
            return {kind: found.get(kind, 0) for kind in ('reuse_index', 'fingerprints', 'matched_evidence', 'project_list')}
        # One read a game answers both searches below, and the next function's (donor_index.py).
        current = {p['id']: revisions(p['id']) for p in projects}
        games = {pid: self._donors.game(pid, tuple(found[kind] for kind in DONOR_KINDS),
                                        lambda sql, *a, pid=pid: peek(pid, sql, *a)) for pid, found in current.items()}
        exact = []
        for other in projects:
            ids = self._donors.exact(games[other['id']], compiler, target.key)
            if not ids:
                continue
            found = small(other['id'],
                "SELECT i.function_id,f.name FROM cross_game_index i JOIN functions f ON f.id=i.function_id "
                "AND f.status='matched' WHERE i.project_id=? AND i.fingerprint=? AND i.compiler=? LIMIT ?",
                other['id'], target.key, compiler, limit)
            exact.extend(dict(row) | {'game':other['name'], 'source_slug':other['slug']} for row in found)
            if len(exact) >= limit:break
        hints = [{"name": r["name"], "game": r["game"], "score": 1.0, "kind": "verified C in another game",
                  "function_id": r["function_id"], 'source_slug':r['source_slug']} for r in exact[:limit]]
        for r in self.net.store.all("SELECT corpus,name FROM sdk_signatures WHERE arch=? AND big_endian=? "
                                    "AND fingerprint=?", proj["arch"], proj["big_endian"], target.key):
            from .sdk_library import allowed
            if not allowed(self.net, proj, r["corpus"]):
                continue
            hints.append({"name": r["name"], "game": r["corpus"], "score": 1.0,
                          "kind": "SDK object signature; name only"})
        from .sdk_hypotheses import hints as library_hints
        hints += library_hints(self.net, proj, fn, limit)
        if proj["arch"] != "mips" or len(hints) >= limit:
            return finish(hints)
        def candidates():
            # Limit metadata before reading any target blobs. Sorting the old joined projection materialized code
            # bytes for every size-compatible function.
            shortlist = []
            by_project = {p['id']:p for p in projects}
            for other in projects:
                shortlist.extend((*row, other['id']) for row in self._donors.near(games[other['id']], compiler, target.key,
                    target.size, max(ACROSS_MIN_BYTES, int(target.size * .75)), int(target.size / .75), 400))
            shortlist.sort(key=lambda row: row[:2])
            selected = defaultdict(dict)
            for _, fid, size, print_, pid in shortlist[:400]:
                selected[pid][fid] = (size, print_)
            big = bool(proj['big_endian'])
            decoded = self._donors.mnemonics({(pid, fid): found for pid, ids in selected.items() for fid, found in sorted(ids.items())}, big,
                lambda pid, ids: peek(pid, 'SELECT id AS function_id,target,vram FROM functions WHERE project_id=? '
                                           'AND id IN (SELECT value FROM json_each(?))', pid, json.dumps(ids)),
                lambda row: similarity.mips_mnemonics(row['target'], big, row['vram'] or 0))
            ops = similarity.mips_mnemonics(fn['target'], big, fn['vram'] or 0)
            owner = {str(fid): pid for pid, fid in decoded}
            ranked = similarity.rank(ops, {str(fid): found for (_, fid), found in decoded.items()}, top=limit, floor=.8)
            names = {}
            for pid in {owner[fid] for fid, _ in ranked}:
                names |= {str(r['function_id']): r['name'] for r in peek(pid,
                    "SELECT id AS function_id,name FROM functions WHERE project_id=? AND status='matched' "
                    'AND id IN (SELECT value FROM json_each(?))', pid, json.dumps([int(f) for f, _ in ranked if owner[f] == pid]))}
            return [{'name':names[fid], 'game':by_project[owner[fid]]['name'], 'score':round(score,3),
                     'kind':'similar code; unverified', 'function_id':int(fid), 'source_slug':by_project[owner[fid]]['slug']}
                    for fid, score in ranked if fid in names]
        version = (self.net.store.read_version('project_list'), tuple((pid, *found.values()) for pid, found in current.items()))
        # Keep only the strongest names/IDs/scores, never the 400 target blobs or decoded instruction lists.
        hints += self.net.project_store(proj['id']).read_cache.get(('suggestion-shortlist', proj['id'], target.key, compiler, target.size, limit),
                                              version, candidates)
        return finish(hints)

    def import_sdk_objects(self, path: Path, corpus: str) -> int:
        """Index only signatures and names from a user-selected local ELF object or ar archive."""
        if not path.is_file() or path.suffix.lower() not in (".o", ".a"):
            raise NetworkError("Choose a local .o or .a SDK object file")
        if path.stat().st_size > 100 * 1024 * 1024:
            raise NetworkError("SDK object archive is larger than 100 MB")
        data = path.read_bytes()
        members = [data] if path.suffix.lower() == ".o" else _ar_members(data)
        signatures = []
        shapes = []
        for member in members:
            try:
                from elftools.common.exceptions import ELFError
                from elftools.elf.elffile import ELFFile
                elf = ELFFile(BytesIO(member))
                machine = _MACHINE.get(elf["e_machine"])
                if machine is None:
                    continue
                arch_id, order = machine
                big = int((order or ("little" if elf.little_endian else "big")) == "big")
                from .sdk_assembly import object_prints as sdk_prints
                from .sdk_hypotheses import shapes as library_shapes
                prints = sdk_prints(member)
                shapes += library_shapes(member, corpus, prints)
                signatures += [(corpus, arch_id, big, name, p.key, p.size)
                               for name, p in prints.items() if p.size >= ACROSS_MIN_BYTES]
            except (ELFError, ValueError, KeyError, OSError):
                continue  # an archive can contain a non-object symbol table
        with self.net.store.tx() as db:
            db.executemany("INSERT OR IGNORE INTO sdk_signatures(corpus,arch,big_endian,name,fingerprint,size) "
                           "VALUES(?,?,?,?,?,?)", signatures)
            db.executemany("INSERT OR REPLACE INTO sdk_shapes VALUES(?,?,?,?,?,?,?)", shapes)
        from .sdk_assembly import index as index_reference
        with self.net.store.tx() as db:index_reference(db,path,corpus)
        return len(signatures)

    def reuse_names(self, slug: str, job: Job | None = None, *, donor_slug: str | None = None) -> int:
        """Infer names from exact verified donors, preserving existing names and rejecting ambiguity.

        These are inferred names, not proof of the original source's spelling. Tiny generic functions
        are excluded. The normal rename operation checks all existing matches before saving changes.
        """
        from .. import consoles
        from .function_names import generated, record
        from .function_names import state as name_state

        proj = self.net.project_row(slug)
        if slug in self.net.links:
            return 0
        cfg = self.net.cfg(proj)
        console = consoles.of(cfg)
        mine = self.prints(proj)
        wanted = {p.key for p in mine.values() if p.size >= ACROSS_MIN_BYTES and not p.asm}
        donors = []  # in catalog order: the first donor of a name gives its provenance
        for catalog in self.net.store.all("SELECT id,slug FROM projects WHERE id != ?", proj['id']):
            other = self.net.project_store(catalog['id']).one('SELECT * FROM projects WHERE id=?', catalog['id'])
            if other is None:raise NetworkError('A donor project is missing from its database. Restore it before searching.')
            from .maintenance import checkpoint
            checkpoint()
            if job is not None and job.stop.is_set():
                return 0
            if donor_slug is not None and other["slug"] != donor_slug:
                continue
            if other["slug"] in self.net.links:
                continue
            try:
                con = consoles.of(self.net.cfg(other))
                if (con.arch, con.big_endian) != (console.arch, console.big_endian):
                    continue
                rows = self.net.project_store(other['id']).all("SELECT id,name,meta FROM functions WHERE project_id=? AND status='matched'",
                                          other["id"])
                if not rows:
                    continue
                prints = self.prints(other)
                for row in rows:
                    p = prints.get(row["id"])
                    name = (json.loads(row["meta"] or "{}").get("real") or p.name or row["name"].split("@")[0]) if p else ""
                    if p and p.key in wanted and not p.asm and IDENT.fullmatch(name) and not generated(name) and not name.startswith('func_'):
                        donors.append({"key": p.key, "name": name, "provenance": {
                            "source_project": other["slug"], "source_function_id": row["id"], "source_name": name}})
            except (NetworkError, OSError, ValueError):
                continue  # moved or incompletely prepared donor
        # Naming needs no C or disassembly; resolving packed payloads here can stall reuse.
        rows = self.net.project_store(proj['id']).all("SELECT id,name,meta FROM functions WHERE project_id=?", proj["id"])
        # Which functions take which name: decomp-mcp-gateway name-candidates (app/name_candidates.py).
        from .name_candidates import select
        store = self.net.project_store(proj['id'])
        claimed = [r["function_id"] for r in store.all(
            "SELECT c.function_id FROM claims c JOIN functions f ON f.id=c.function_id WHERE f.project_id=?", proj["id"])]
        targets = []
        for row in rows:
            naming = name_state(row)
            p = mine.get(row["id"])
            targets.append({"id": row["id"], "key": p.key if p else None,
                            "skip": p is None or naming["named"] or naming["renamed"]})
        by_id = {r["id"]: r for r in rows}
        candidates = [(by_id[c["id"]], c["name"], c["provenance"]) for c in select(
            {"donors": donors, "targets": targets, "taken": sorted({r["name"] for r in rows}),
             "claimed": claimed, "limit": 32})]
        if not candidates or (job is not None and job.stop.is_set()):
            return 0
        agent, _ = self.net.local_agent("autopilot")
        if not self.net.fork_slug(slug):
            try:
                result = self.net.rename_symbols(agent, slug, [(r["name"], n) for r, n, _ in candidates],
                                                 "Names inferred from exact verified functions in other projects")
            except (NetworkError, OSError, ValueError):
                return 0
            if not result.startswith("✅"):
                return 0
            with self.net.project_store(proj['id']).tx() as db:
                for row, name, provenance in candidates:
                    record(db, row["id"], row["name"], name, method="exact_cross_game", **provenance)
            return len(candidates)
        renamed = 0
        for row, name, provenance in candidates[:4]:
            if job is not None and job.stop.is_set():
                break
            try:
                result = self.net.rename_symbol(agent, slug, row["name"], name,
                                                "Name inferred from an exact verified function in "
                                                + provenance["source_project"])
            except (NetworkError, OSError, ValueError):
                continue
            if not result.startswith("✅"):
                continue
            with self.net.project_store(proj['id']).tx() as db:
                record(db, row["id"], row["name"], name, method="exact_cross_game", **provenance)
            renamed += 1
        return renamed

    def _fork_to_rom(self, agent, proj, other, wanted, mine, job) -> int:
        """Try imported, verified C against identical ROM fingerprints; only the ROM judge accepts it.

        Manual searches can verify a donor's per-file compiler and private header before falling back
        to the destination context.
        """
        from .. import consoles

        # Only a function with one of the wanted fingerprints is tried (a manual search also looks inside merged
        # functions and past relocation layouts): a donor with none is not read at all (fork_keys).
        if not getattr(job, 'cross_exhaustive', False) and not self.fork_shares(other, wanted):
            return 0
        _, fp, cfg = self.net.forks.get(other["slug"])
        console = consoles.of(cfg)
        if console.arch != proj["arch"] or console.big_endian != bool(proj["big_endian"]):
            return 0
        bounded = job is not None and hasattr(job, "reuse_limit")
        from .cross_game_progress import report
        donors = self.net.project_store(other['id']).all(
            "SELECT id,project_id,name,unit,meta FROM functions WHERE project_id=? AND status='matched'", other["id"])
        if not donors:
            return 0  # nothing to lend; a project never set up has no objdiff.json to read either
        report(job, 'Reading imported target objects', game=other['name'])
        theirs = self._fork_prints(other, matched_only=True, job=job)
        matched = 0
        checked = defaultdict(set)
        from . import donor_build, donor_relocations, donor_unit
        from .donor_boundaries import merged_candidates, recover
        manual = getattr(job, 'cross_exhaustive', False)
        build = donor_build.Settings(fp) if manual and hasattr(fp, 'root') else None
        units = {unit.name: unit for unit in fp.units()} if build else {}
        merged = merged_candidates(self.net, proj, theirs.values(), job) if manual else {}
        relaxed = donor_relocations.candidates(self.net, proj, theirs.values(), job) if manual else {}
        identical = donor_relocations.identical_targets(mine, theirs.values(), job) if manual else {}
        label = self.net.symbols(proj['id']).label if relaxed or identical else None
        if manual:
            # A common library wrapper can match the fingerprints of dozens of
            # overlay functions. Try specific leads before spending time on fan-out.
            def priority(row):
                fingerprint = theirs.get(row['id'])
                if not fingerprint or fingerprint.asm:
                    return (2, 0)
                key = fingerprint.key
                count = len(set(wanted.get(key, ())).union(relaxed.get(key, ())))
                if count:
                    return (0, count)
                return (1 if key in merged else 2, 0)
            donors.sort(key=priority)
        # Exhaust identical bytes across all donor files before fanning out
        # through masked fingerprints that can describe many unrelated functions.
        exact_donors = ((a, True) for a in donors if a['id'] in theirs
                        and theirs[a['id']].raw_digest in identical)
        checked_lock = threading.Lock()
        from .cross_fanout import Fanout, count

        def trial(a, pa, b_id, identical_only):
            """One candidate from donor `a` on function `b_id`; 1 if it matched. Runs in the stage's fan-out."""
            if job is not None and (job.stop.is_set() or (bounded and (
                    job.reuse_attempts >= job.reuse_limit or time.monotonic() >= job.reuse_deadline))):
                return 0
            b = self.net.project_store(proj['id']).one("SELECT * FROM functions WHERE id=? AND status='open'", b_id)
            if b is None or self.net.project_store(proj['id']).one("SELECT 1 FROM claims WHERE function_id=?", b_id):
                return 0
            if b["size"] != pa.size:  # A recovered boundary can shorten an entry from the initial index.
                return 0
            target = mine.get(b_id)
            if target is None or target.key != pa.key:
                target = donor_relocations.donor_refs(pa, b, label) if pa.layout is not None else None
            donor_name = pa.name or a["name"].split("@")[0]
            names = renames(pa, target, donor_name, b["name"]) if target else None
            overlay_names = donor_relocations.overlay_names(self.net, proj, b, pa, donor_name) if build else None
            if names is None:
                names = overlay_names
            if self.net.forks.is_asm(other, a):
                return 0
            unit = units.get(a['unit'])
            settings = build.for_unit(unit) if unit is not None else None
            replacement = build.replacement_source(unit, donor_name) if unit is not None else None
            # A donor with no Makefile (one decompdecomp itself builds: build.json) declares each file's types and
            # callees in that file, not in this game's header: where the function alone doesn't match, its whole
            # file is built with this function's own compiler.
            own_build = bool(build and unit is not None and not (settings or replacement))
            if own_build:
                settings = dict(compiler_for(self.net.cfg(proj), b['vram'], b))
            if names is None and not (settings or replacement):
                return 0
            original = self.net.forks._current_source(fp, a)
            source = apply(original, names) if original and names is not None else None
            private_source = settings and (original or (
                proj['arch'] == 'mips' and donor_unit.has_owned_definition(fp.root, unit, donor_name)))
            if source is None and not (replacement or private_source):
                return 0
            # Let the compiled object's relocations drive private verification when
            # static mapping is ambiguous. Generic source reuse still needs a mapping.
            trial_names = names if names is not None else {}
            known_miss = source is not None and self._missed(b_id, source, project_id=proj['id'])
            if known_miss and not (settings or replacement):
                return 0
            count(job, cross_candidates=1, cross_tried=1, **({'reuse_attempts': 1} if bounded else {}))
            # Not for a borrowed compiler: the similar-code pass maps addresses from the instructions, which matched
            # 33 functions of one wrestling game that this trial's names missed, and it skips donors marked here.
            if manual and not own_build:
                with checked_lock:
                    checked[b_id].add(a['id'])
            report(job, 'Compiling candidate', game=other['name'], function=b['name'], donor=a['name'])
            outcome, why = 'skip', ''
            fallback = None

            def function_alone():
                return self._attempt_twin(agent, proj, a, b, source, origin=f" in {other['name']}", mapping=names)

            alone = source is not None and not known_miss and not (job and job.stop.is_set())
            if own_build and alone:
                fallback, alone_why = function_alone()
                outcome, why, alone = fallback, alone_why, False
            if outcome != 'match' and (settings or replacement):
                try:
                    outcome, why = donor_build.verify(
                        self.net, proj, b, other, a, trial_names, settings, agent, job, build.headers,
                        **({'replacement': replacement} if replacement else {}))
                    if outcome == 'miss' and overlay_names is not None and overlay_names != names and not job.stop.is_set():
                        outcome, why = donor_build.verify(
                            self.net, proj, b, other, a, overlay_names, settings, agent, job, build.headers)
                    if outcome != 'match' and unit is not None and not job.stop.is_set():
                        fallback_settings = build.fallback_for_unit(unit, settings)
                        if fallback_settings:
                            alternate, detail = donor_build.verify(
                                self.net, proj, b, other, a, trial_names, fallback_settings, agent, job,
                                build.headers)
                            if alternate == 'match' or not why:
                                outcome, why = alternate, detail
                    if outcome == 'miss' and identical_only and why.startswith(donor_build.LENGTH_MISS):
                        for alternate_settings, alternate_body in donor_build.optimization_trials(settings, replacement):
                            if job.stop.is_set():
                                break
                            alternate, detail = donor_build.verify(
                                self.net, proj, b, other, a, trial_names, alternate_settings, agent, job,
                                build.headers, replacement=alternate_body)
                            if alternate == 'match':
                                outcome, why = alternate, f'Alternate donor optimization: {detail}'
                                break
                except (NetworkError, OSError, ValueError) as error:
                    outcome, why = 'skip', str(error)
            if outcome != 'match' and alone and not (job and job.stop.is_set()):
                fallback, alone_why = function_alone()
                if fallback == 'match' or not why:
                    outcome, why = fallback, alone_why
            now = time.time()
            attempt_row = (proj["id"], b_id, other["id"], a["id"], outcome, why[:WHY_CHARS], now)
            miss_row = (b_id, self._miss_key(source), proj["id"], now, alone_why) if fallback == "miss" else None
            fanout.record_attempt(self.net.project_store(proj['id']), attempt_row, miss_row)
            if outcome != "match":
                return 0
            count(job, cross_matched=1, **({'reuse_matched': 1, 'reuse_bytes': b["size"]} if bounded else {}))
            return 1
        with Fanout(job, purpose='Cross-game imported same-code trials', project=proj['slug']) as fanout:
            for a, identical_only in chain(exact_donors, ((a, False) for a in donors)):
                pa = theirs.get(a["id"])
                if pa is None or pa.asm:
                    continue
                found = list(wanted.get(pa.key, ()))
                if not identical_only and pa.key in merged and not job.stop.is_set():
                    fanout.drain()  # recovering a boundary changes functions the running trials may judge
                    try:
                        repaired = recover(self, proj, other, fp, a, pa, merged[pa.key], job)
                    except NetworkError as error:
                        log.info("twins: unable to recover a boundary for %s: %s", a["name"], error)
                        repaired = None
                    if repaired is not None:
                        row, fingerprint = repaired
                        mine[row['id']] = fingerprint
                        wanted.setdefault(pa.key, []).append(row['id'])
                        found.append(row['id'])
                same_bytes = identical.get(pa.raw_digest, ())
                candidates = same_bytes if identical_only else dict.fromkeys([*found, *relaxed.get(pa.key, ())])
                for b_id in candidates:
                    if not identical_only and b_id in same_bytes:
                        continue
                    if job is not None and (job.stop.is_set() or (bounded and (
                            job.reuse_attempts >= job.reuse_limit or time.monotonic() >= job.reuse_deadline))):
                        break
                    fanout.submit(b_id, functools.partial(trial, a, pa, b_id, identical_only))
                else:
                    continue
                break
        matched += fanout.matched
        if build and proj['arch'] == 'mips' and not job.stop.is_set():
            from . import imported_literals

            matched += imported_literals.run(self, agent, proj, other, donors, theirs, units, build, job, checked=checked)
        return matched

    def _try_pair(self, agent, proj, a, b, *, partial=False) -> str:
        try:
            source = self.source_for(proj, a, b, partial=True) if partial else self.source_for(proj, a, b)
        except (NetworkError, OSError, ValueError) as e:
            log.info("twins: %s from %s not tried: %s", b["name"], a["name"], str(e)[:WHY_CHARS])
            return "skip"
        if not source:
            if (self.net.fork_slug(proj["slug"]) and self.net.forks.is_asm(proj, a)
                    and self.net.forks.mark_asm(b, a["name"])):
                return "asm"
            return "skip"
        if self._missed(b["id"], source if partial else self._keyed(proj, a, b, source), project_id=proj["id"]):
            return "known"
        if partial:
            feedback = {}
            outcome, why = self._attempt_twin(agent, proj, a, b, source, feedback=feedback, partial=True)
            if outcome == 'miss' and feedback.get('score') is not None and (
                    b['best_score'] is None or feedback['score'] < b['best_score']):
                outcome = 'improved'
        else:
            outcome, why = self._attempt_twin(agent, proj, a, b, source)
            if outcome == 'miss' and (profile := self.donor_profile(proj, a, b)):
                from . import lookalike_profiles
                note = f"/* identical to {a['name']} (matched), with its names changed by decompdecomp */\n"
                tried, said, _ = lookalike_profiles.trial(self.net, agent, proj, b, note + source, profile, budget=8)
                if tried == 'match':
                    outcome = 'match'
                elif tried == 'miss':
                    why = said
        if outcome in ('miss', 'improved'):
            key = source if partial else self._keyed(proj, a, b, source)
            with self.net.project_store(proj['id']).tx() as db:
                db.execute("INSERT OR REPLACE INTO twin_misses(function_id, source_hash, project_id, at, why) "
                           "VALUES(?,?,?,?,?)", (b["id"], self._miss_key(key), proj["id"], time.time(), why))
        return outcome

    def miss_why(self, b_id: int, *, project_id=None) -> str | None:
        """What the last try of its twin's code said (the compiler's first error, or how close it came)."""
        store = self.net.project_store(project_id) if project_id is not None else self.net.store
        row = store.one("SELECT why FROM twin_misses WHERE function_id=? ORDER BY at DESC LIMIT 1", b_id)
        return row["why"] if row else None

    @staticmethod
    def _why(res: dict) -> str:
        """The gist of a try that didn't match: the compiler's first error, or how close it came."""
        if res.get("score") is None:
            said = [ln.strip(" #") for ln in (res.get("text") or "").splitlines()]
            # GCC's errors carry no word in common ("conflicting types for", "request for member"): any message at
            # a file's line that isn't a warning or a pointer back, else the words other compilers use
            lines = [ln for ln in said if re.search(r"[\w)]:\d+: ", ln)
                     and not re.search(r"warning|previous |In function|At top level|each undeclared|for each function", ln)]
            lines = lines or [ln for ln in said
                              if re.search(r"undefined|undeclared|expected|illegal|redefin|not a |declaration|conversion", ln)]
            return (lines[0] if lines else "it didn't build")[:WHY_CHARS]
        return (res.get("text") or "").splitlines()[0][:WHY_CHARS] if res.get("text") else f"score {res.get('score')}"

    def _attempt_twin(self, agent, proj, a, b, source: str, origin: str = "", theirs: bool = False,
                      similar: bool = False, feedback: dict | None = None, mapping: dict | None = None, *, partial=False) -> tuple[str, str]:
        """match | miss | skip for a's code made into b's (`source`). `theirs`: a is another project's, so the tries
        that take more from a's file (its types, includes, declarations) don't apply: twin_source took its
        declarations already."""
        relation = "adapted from similar verified C in" if similar else "identical to"
        note = f"/* {relation} {a['name']}{origin} (matched), with its names changed by decompdecomp */\n"
        if partial:
            note = f"/* Draft from identical target {a['name']}, retargeted and judged independently. */\n"
        if mapping is not None and self.net.is_rom(proj) and not self.net.fork_slug(proj['slug']):
            from .repair_mappings import remember
            remember(self.net, a, b, note + source, mapping)
        try:
            if theirs:
                res = self.net.forks.attempt(agent, proj["slug"], b["name"], note + source, keep=False)
            elif self.net.fork_slug(proj["slug"]):
                forks, slug, src, prelude = self.net.forks, proj["slug"], source, ""
                res = forks.attempt(agent, slug, b["name"], note + src, keep=False)
                if res.get("score") is None and (types := forks.twin_types(proj, a, b, src)):  # a type a's file has
                    prelude = types
                    res = forks.attempt(agent, slug, b["name"], note + src, keep=False, prelude=prelude)
                if res.get("score") is None and (more := self.source_for(proj, a, b, includes=True)) and more != src:
                    src, prelude = more, forks.twin_types(proj, a, b, more)
                    res = forks.attempt(agent, slug, b["name"], note + src, keep=False, prelude=prelude)
                if res.get("score") is not None and not res.get("percent") and (c := forks.c_linkage(proj, a, b, src)):
                    src = c  # built, but nothing of it in the object: C code in a C++ file, its name mangled
                    res = forks.attempt(agent, slug, b["name"], note + src, keep=False, prelude=prelude)
                # the compiler names one undeclared name per build (a callee b's file declares further down, say):
                # declared as the files declare it, then built again
                prints, decls = self.prints(proj), []
                names = self._fork_names(prints[a["id"]], prints[b["id"]], a, b) if a["id"] in prints and b["id"] in prints else None
                for _ in range(UNDECLARED_RETRIES):
                    m = names is not None and res.get("score") is None and \
                        re.search(r"undefined identifier '(\w+)'", res.get("text") or "")
                    if not m:
                        break
                    decl = forks.twin_declaration(proj, a, b, m.group(1), names)
                    if not decl or decl in decls:
                        break
                    decls.append(decl)  # after the file's includes: also when the file declares it further down
                    res = forks.attempt(agent, slug, b["name"], note + src, keep=False,
                                        prelude="\n".join([prelude, *decls]).strip("\n"))
            else:
                # Saved files follow through the progress watcher, as for autopilot's drafts: syncing them before and
                # after each try took most of a try's time on a big game.
                res = self.net.try_quietly(agent, proj, b, note + source, synchronize=False)
        except (NetworkError, ReadPending) as e:
            log.info("twins: %s from %s: %s", b["name"], a["name"], str(e)[:WHY_CHARS])
            return "skip", ""
        if feedback is not None:
            feedback.update(res)
        return ("match", "") if res.get("matched") else ("miss", self._why(res))

    def run(self, slug: str, job: Job | None = None, only: set[int] | None = None, workers: int = 3, *, full_pass=False) -> Job:
        """Try matched code on every unmatched twin (or the twins of `only`), until a pass matches nothing new
        (a twin that matches can be the matched member of another group's pair next time)."""

        from . import workers as background_workers
        workers = max(1, min(workers, background_workers.WORKERS))
        proj = self.net.project_row(slug)
        job = job or Job()
        if only is None and not full_pass:  # (a pass after a match runs beside the full one: the overview shows the full one)
            self.jobs[slug] = job
            job.ordered.set()
        agent, _ = self.net.local_agent("autopilot")
        if self.net.fork_slug(slug):
            workers = min(workers, 2)  # each try builds a file
        seen: set[tuple[int, int]] = set()
        try:
            for _ in range(6):
                from .maintenance import checkpoint
                checkpoint()
                tried = {q[1] for q in seen}
                pairs = [p for p in self.pairs(proj, only) if p not in seen and p[1] not in tried]
                if not pairs or job.stop.is_set():
                    break
                seen |= set(pairs)
                job.pairs += len(pairs)
                before = job.matched

                fresh: set[int] = set()

                progress_lock = threading.Lock()
                tally = {"done": 0, "total": 0}
                active = {}
                from .cross_game_progress import report
                def publish(active=active, tally=tally):
                    report(job, 'Checking identical code in this game', done=tally['done'],
                           total=tally['total'], function=', '.join(active.values()))
                def one(pair: tuple[int, int], active=active, tally=tally,
                        progress_lock=progress_lock, publish=publish) -> None:
                    if job.stop.is_set():
                        return
                    with progress_lock:
                        fn = self.net.project_store(slug).one('SELECT name FROM functions WHERE id=?', pair[1])
                        active[pair[1]] = fn['name'] if fn else str(pair[1])
                        publish()
                    try:
                        from . import maintenance
                        with maintenance.foreground(job.foreground):
                            outcome = self.try_pair(agent, proj, *pair)
                    except Exception as e:  # one odd function must not stop the rest
                        log.info("twins: %s failed: %s", pair, e)
                        outcome = "skip"
                    with progress_lock:
                        active.pop(pair[1], None)
                        tally['done'] += 1
                        publish()
                    job.tried += outcome not in ("skip", "asm", "known")
                    job.matched += outcome == "match"
                    job.asm += outcome == "asm"
                    if outcome == "match":
                        fresh.add(pair[1])  # noqa: B023  called within this pass of the loop

                by_target: dict[int, tuple[int, int]] = {}
                for p in pairs:  # one try per unmatched function, unless its twin's code already failed on it
                    if p[1] not in by_target and not self.known_miss(proj, *p):
                        by_target[p[1]] = p
                with self.net.project_store(slug).tx() as db:  # agents leave these for last meanwhile: they may be free in a minute
                    db.executemany("UPDATE functions SET boost=-1 WHERE id=? AND status='open'", [(b,) for b in by_target])
                tally['total'] = len(by_target)
                publish()
                with Executor(purpose='Identical-function reuse', project=slug, stop=job.stop.set, max_workers=workers) as pool:
                    list(pool.map(inherit_capture_policy(one), by_target.values()))
                if job.matched == before:
                    break
                if only is not None:
                    only = fresh  # the next pass: twins of what this one matched (a whole run already covered all)
        finally:
            if not full_pass:
                job.state = "stopped" if job.stop.is_set() else "done"
            if job.matched:
                with self.net.project_store(slug).tx() as db:
                    self.net._event(db, proj["id"], agent.id, "autopilot",
                                    f"{job.matched} functions matched from identical code elsewhere in the game")
        return job

    def after_match(self, proj, fid: int) -> None:
        """A function just matched: try its code on its twins soon, in the background (debounced per project, so
        a burst of matches is one pass)."""
        if proj["slug"] in self.net.links:
            return
        with self._lock:
            self._queue[proj["id"]].add(fid)
            if proj["id"] in self._busy:
                return
            self._busy.add(proj["id"])

        def work() -> None:
            from .workers import lower_priority
            lower_priority()
            failures = 0
            try:
                while True:
                    time.sleep(2 if not failures else min(AFTER_MATCH_BACKOFF * failures, 300))
                    with self._lock:
                        batch = self._queue.pop(proj["id"], set())
                        if not batch:
                            self._busy.discard(proj["id"])
                            return
                    # A successful source build does not change the original target fingerprints. Keep their
                    # cache (and its normal target-object expiry); layout edits explicitly call forget(). Looking
                    # the kind up here also used to synchronize saved progress before every propagation batch.
                    try:
                        from . import maintenance
                        with maintenance.slot():
                            maintenance.checkpoint()
                            if self.pairs(proj, batch):
                                self.run(proj["slug"], only=batch)
                                # Leave the full pass's ordering in place while it is still running.
                                self.update_boosts(proj, pending=self._full_running(proj["slug"]))
                            failures = 0
                            # and their look-alikes: the donor's C with their names, constants and its profile
                            # (their own trials are cached as misses; a failure here does not retry the twins)
                            try:
                                from . import similar_matches
                                similar_matches.after_match(self, proj, batch)
                            except Exception as e:
                                log.info("look-alikes after a match: %s", e)
                    except Exception as e:
                        # A failed batch used to be gone until the next full pass: a twin with identical bytes and
                        # relocations waited three hours under load (a timed-out shared wait for the fingerprints
                        # is the likely failure). Put it back and try again after a pause, a few times.
                        failures += 1
                        if failures <= AFTER_MATCH_RETRIES:
                            log.warning("twins after a match (%s, %d functions), trying again: %s",
                                        proj["slug"], len(batch), e)
                            with self._lock:
                                self._queue[proj["id"]].update(batch)
                        else:
                            log.warning("twins after a match (%s): %d functions left for the next full pass: %s",
                                        proj["slug"], len(batch), e)
                            failures = 0
            finally:
                with self._lock:
                    self._busy.discard(proj["id"])

        threading.Thread(target=work, daemon=True, name=f"twins-{proj['slug']}").start()
