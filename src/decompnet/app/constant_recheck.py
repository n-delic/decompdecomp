"""Matches saved while the judge compared none of their constants are judged again.

The ROM judge read no bytes for a float pool no segment maps, took that for .bss and compared nothing, so C with any
constant matched (rom/match.py, `data_read`). Check again (engine.recheck) judges each match whose code loads from
such an address and reopens those whose constants differ: their C stays as the best attempt, with only the constants
left to put right. ROM mode, MIPS (the only linker that compares a candidate's own data).
"""
import json

from .. import consoles
from ..arch import mips
from ..network import NetworkError

# Raised when this check has to run again on every project (a config key, so it runs once per project)
REVISION = 2
KEY = "constants_checked"
# The judge's problems that say the constants alone are wrong (rom/match.py's `verify_data`)
DATA_PROBLEMS = ("your data for ", "your constant for ")
_LOADS = {0x23, 0x31, 0x35}  # lw, lwc1, ldc1


def _addresses(fn) -> set[int]:
    """The addresses the function's code loads from: its references, and the `lui`/load pairs the disassembler left as
    plain numbers."""
    relocs = json.loads(fn["relocs"] or "[]")
    found = {address for _, kind, address in relocs if kind in (6, 7)}  # %lo, $gp-relative
    named = {offset for offset, _, _ in relocs}
    code, order = bytes(fn["target"] or b""), "big" if fn["big_endian"] else "little"
    high: dict[int, int] = {}
    for offset in range(0, len(code) - 3, 4):
        word = int.from_bytes(code[offset:offset + 4], order)
        opcode, base, register = word >> 26, (word >> 21) & 31, (word >> 16) & 31
        if offset in named:
            continue
        if opcode == mips.LUI:
            high[register] = (word & 0xFFFF) << 16
        elif opcode in _LOADS and base in high:
            found.add((high[base] + mips.signed_immediate(word)) & 0xFFFFFFFF)
    return found


def _unchecked(net, proj, fn, loaded) -> bool:
    """Whether the function loads from an address where the judge used to compare nothing, or another file's bytes:
    one no mapping has bytes for, or one only the game's loader table maps (`Console.loader_images`)."""
    addresses = _addresses(fn)
    if not addresses:
        return False
    read = net.reader(proj, fn)
    if not hasattr(read, "own_image"):
        return False
    try:
        if any(read(address, 4) is None for address in addresses):
            return True
    except NetworkError:  # several overlays hold the address: the judge never skipped that
        return False
    offset = fn.get("rom_offset")
    return offset is not None and any(
        start <= offset < start + end - vram and any(vram <= address < end for address in addresses)
        for start, vram, end in loaded)


def _loader_images(net, proj) -> list[tuple[int, int, int]]:
    cfg = net.cfg(proj)
    if not cfg.get("platform"):
        return []
    return consoles.get(cfg["platform"]).loader_images(net._rom(proj)[0], cfg["segments"])


def run(net, proj, log=print) -> int:
    """Reopen the matches whose constants differ from the game's; how many."""
    store = net.project_store(proj["id"])
    big_endian = bool(net.cfg(proj).get("big_endian", True))
    matched = store.all("SELECT * FROM functions WHERE project_id=? AND status='matched' AND gone_mark IS NULL",
                        proj["id"])
    loaded = _loader_images(net, proj) if matched else []
    suspects = [fn for fn in matched if _unchecked(net, proj, dict(fn) | {"big_endian": big_endian}, loaded)]
    wrong = []
    for done, fn in enumerate(suspects, 1):
        getattr(log, "check_cancel", lambda: None)()
        getattr(log, "progress", lambda value: None)(
            {"phase": "Checking matched constants", "done": done, "total": len(suspects)})
        result = net._compile(proj, net._context(proj["id"], fn["unit"])["header"], fn["matched_source"] or "", fn)
        if not result.ok:
            continue
        _, verdict, problems = net._evaluate(fn, proj, result.obj, diagnostics=False)
        if verdict is False and problems and all(p.startswith(DATA_PROBLEMS) for p in problems):
            log(f"{fn['name']}: {problems[0]}")
            wrong.append(fn["name"])
    return len(net._reopen(proj, wrong, "its C has constants the game doesn't"))
