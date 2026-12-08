"""Automatic detection of MIPS assembly cooperative fiber switches (swapcontext) for the Wasm/PC port.

Some N64 games implement a user-space cooperative coroutine scheduler with a small leaf assembly routine that saves
callee-saved registers ($ra, $sp, $s0..$s7, $fp, ...) into one argument pointer ($a0 or $a1), restores them from the
other argument pointer at the same offsets, and returns via `jr $ra` onto the target stack.

In the Wasm/PC port, functions run on the host OS / Wasm stack rather than the emulated MIPS $sp stack, so running that
assembly routine through the MIPS interpreter recurses infinitely instead of unwinding back to the scheduler. This
module proves from the ROM's MIPS machine code which function is a swapcontext routine (which argument is `to_ctx` vs
`from_ctx`, and the offset of the saved `$ra`/entry PC), also finds thin pass-through C wrappers around it, and emits
minimal C shims calling `port_fiber_swap` in the N64 host (respecting any manual user override in `port/wasm/src/` or
`port/wasm/overrides/`).
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

_OP_SW = 0x2B
_OP_LW = 0x23
_OP_JAL = 0x03
_JR_RA = 0x03E00008
_REG_A0 = 4
_REG_A1 = 5
_REG_SP = 29
_REG_FP = 30
_REG_RA = 31
_CALLEE_SAVED = frozenset({16, 17, 18, 19, 20, 21, 22, 23, _REG_FP})

_COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
_WRAPPER_BODY = re.compile(
    r"\b(?P<name>[A-Za-z_]\w*)\s*\([^)]*\)\s*\{\s*(?:return\s+)?(?P<callee>[A-Za-z_]\w*)\s*\([^;{}]*\)\s*;\s*\}"
)


def _signed16(val: int) -> int:
    return val - 0x10000 if val & 0x8000 else val


def detect_swapcontext(words: list[int]) -> dict | None:
    """Inspect a big-endian MIPS function's instruction words for a leaf `swapcontext(to, from)` routine.

    Returns {"to_arg": 0|1, "from_arg": 0|1, "ra_offset": int, "sp_offset": int} or None.
    """
    if len(words) < 10 or len(words) > 128:
        return None
    has_jr_ra = False
    stores: dict[int, dict[int, int]] = {_REG_A0: {}, _REG_A1: {}}
    loads: dict[int, dict[int, int]] = {_REG_A0: {}, _REG_A1: {}}
    for word in words:
        op = (word >> 26) & 0x3F
        if op == _OP_JAL:
            return None  # not a leaf
        if op == 0:
            funct = word & 0x3F
            if funct == 9:  # jalr
                return None
            if word == _JR_RA:
                has_jr_ra = True
            continue
        if op not in (_OP_SW, _OP_LW):
            continue
        rs = (word >> 21) & 0x1F
        rt = (word >> 16) & 0x1F
        imm = _signed16(word & 0xFFFF)
        if rs not in (_REG_A0, _REG_A1) or imm < 0:
            continue
        table = stores if op == _OP_SW else loads
        table[rs][rt] = imm
    if not has_jr_ra:
        return None

    for save_reg, load_reg in ((_REG_A1, _REG_A0), (_REG_A0, _REG_A1)):
        sv, ld = stores[save_reg], loads[load_reg]
        if _REG_RA not in sv or _REG_SP not in sv or _REG_RA not in ld or _REG_SP not in ld:
            continue
        if sv[_REG_RA] != ld[_REG_RA] or sv[_REG_SP] != ld[_REG_SP]:
            continue
        saved_callee = sum(1 for r in _CALLEE_SAVED if r in sv and r in ld and sv[r] == ld[r])
        if saved_callee < 2:
            continue
        return {
            "to_arg": load_reg - _REG_A0,
            "from_arg": save_reg - _REG_A0,
            "ra_offset": ld[_REG_RA],
            "sp_offset": ld[_REG_SP],
        }
    return None


def find_fiber_switches(image: bytes, layout: list[dict], code_offsets: dict | None = None) -> list[dict]:
    """Scan functions in `layout` whose bytes are in `image` for MIPS swapcontext routines."""
    offsets = (code_offsets or {}).get("offsets") or {}
    found: list[dict] = []
    for entry in layout or ():
        name = entry.get("name")
        size = int(entry.get("size") or 0)
        if not name or not (40 <= size <= 512) or (size & 3):
            continue
        rom_off = offsets.get(name)
        if rom_off is None:
            rom_off = entry.get("rom")
        if rom_off is None:
            continue
        rom_off = int(rom_off)
        if rom_off < 0 or rom_off + size > len(image):
            continue
        words = list(struct.unpack_from(f">{size // 4}I", image, rom_off))
        spec = detect_swapcontext(words)
        if spec is not None:
            found.append({"name": name, "vram": int(entry.get("vram") or 0), **spec})
    return found


def _is_manual_override(repo: Path, path: Path) -> bool:
    try:
        rel = path.resolve().relative_to(repo.resolve())
    except ValueError:
        return False
    return len(rel.parts) >= 2 and rel.parts[0] == "port"


def find_wrappers(repo: Path, sources: dict[str, Path], switch_names: set[str]) -> dict[str, str]:
    """Find thin C pass-through wrappers whose entire body calls one of `switch_names` (skipping manual overrides)."""
    wrappers: dict[str, str] = {}
    if not switch_names:
        return wrappers
    for filename, path in sources.items():
        if _is_manual_override(repo, path):
            continue
        stem = filename.removesuffix(".c")
        if stem in switch_names:
            continue
        try:
            text = _COMMENT.sub(" ", path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        for match in _WRAPPER_BODY.finditer(text):
            if match.group("name") == stem and match.group("callee") in switch_names:
                wrappers[stem] = match.group("callee")
                break
    return wrappers


def _caller_arity(out: Path, name: str) -> int:
    """Count the maximum arguments callers pass to `name` in gathered C (2 or 3, defaulting to 2)."""
    pat = re.compile(rf"\b{re.escape(name)}\s*\(([^()]*)\)")
    best = 2
    src_dir = out / "src"
    if not src_dir.is_dir():
        return best
    for path in src_dir.glob("*.c"):
        if path.stem == name:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if name not in text:
            continue
        for m in pat.finditer(text):
            raw = m.group(1).strip()
            if not raw or raw == "void":
                continue
            count = raw.count(",") + 1
            if 2 <= count <= 4:
                best = max(best, count)
    return best


def shim_source(name: str, spec: dict, *, arity: int = 2) -> str:
    """Generate a minimal C shim bridging `name` to `port_fiber_swap`."""
    params = ["void *arg0", "void *arg1"] + [f"int arg{i}" for i in range(2, max(arity, 2))]
    unused = "".join(f"    (void)arg{i};\n" for i in range(2, max(arity, 2)))
    to_expr = f"arg{spec['to_arg']}"
    from_expr = f"arg{spec['from_arg']}"
    ra_off = int(spec["ra_offset"])
    entry_expr = "(void *)0" if ra_off == 0 else f"*(void **)((char *){to_expr} + 0x{ra_off:X})"
    return (
        "/* Auto-generated by port/wasm/fibers.py: bridges MIPS swapcontext to host cooperative fibers. */\n"
        "void port_fiber_swap(void *to_ctx, void *from_ctx, void *entry);\n"
        f"void {name}({', '.join(params)}) {{\n"
        f"{unused}"
        f"    port_fiber_swap({to_expr}, {from_expr}, {entry_expr});\n"
        "}\n"
    )


def apply(repo: Path, out: Path, sources: dict[str, Path], manifest: dict, image: bytes,
          code_offsets: dict | None = None, *, log=print) -> list[str]:
    """Detect MIPS swapcontext routines and their thin C wrappers, writing C shims into `out/src/`."""
    switches = find_fiber_switches(image, manifest.get("layout") or [], code_offsets)
    if not switches:
        return []
    by_name = {s["name"]: s for s in switches}
    wrappers = find_wrappers(repo, sources, set(by_name))
    bridged: list[str] = []
    targets: list[tuple[str, dict]] = [(s["name"], s) for s in switches]
    targets += [(w, by_name[callee]) for w, callee in sorted(wrappers.items())]

    for name, spec in targets:
        filename = f"{name}.c"
        existing = sources.get(filename)
        if existing is not None and _is_manual_override(repo, existing):
            continue
        arity = _caller_arity(out, name)
        dest = out / "src" / filename
        text = shim_source(name, spec, arity=arity)
        if not dest.exists() or dest.read_text(encoding="utf-8", errors="replace") != text:
            dest.write_text(text, encoding="utf-8")
        sources[filename] = dest
        bridged.append(name)

    if bridged:
        log("detected cooperative fiber switch (" + ", ".join(bridged) + "): bridged to port_fiber_swap")
    return bridged
