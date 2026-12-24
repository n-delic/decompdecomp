"""Game Boy Advance: the ARM7TDMI (ARM and Thumb, little-endian), agbcc (pret's rebuild of the GCC 2.95-era compiler
most GBA games used), ROM mode.

- header.py: the cartridge's header: the ARM branch at 0, the fixed 0x96 at 0xB2 and the complement checksum at
  0xBD; its title, game code, region and version.
- guides/gba.md: what agents read about matching GBA code, `guides/agbcc.md` about the compiler's habits.

Its demo game is projects/demo-gba (the Demo Quest game built with agbcc, with a blank logo and a computed header
checksum; its built ROM isn't committed).

- split.py: luvdis (with luvdis_run.py and candidates.py) finds the functions, and names the code nothing calls
  directly; a function's assembly, bytes, Thumb/ARM mode and references come from it, and it cuts/adds functions at
  Thumb's 2-byte boundaries. luvdis only reads Thumb: ARM functions are found by their prologue in what it left
  (and read to their return), listed by split.py itself; hand-written ones are set aside (arch/arm.hand_written).
- jump_tables.py: a switch's arms, which luvdis writes as `.byte` rows, disassembled for drafts and briefs.
- export.py, export_build.py: luvdis assembly for the functions still in assembly, the matched C built with agbcc, and
  a tree whose build rebuilds the cartridge byte for byte. Its objdiff.json (one unit per function, the target object
  made by `build.py targets`) lets a repository sync report progress to ByteMatch like an N64 one; an older export is
  migrated by `export.migrate_export` through app/build_tools.py.
- The ARM/Thumb judge is arch/arm.py's (`ArmTarget`, `link`): each candidate is linked at its ROM address and compared
  byte for byte. The Deep Permuter's misses are scored in the gateway (gateway/src/deep_arm.rs, `rust_deep_judge`).

Compilers: agbcc, old_agbcc for the parts built with the older build (compiler ranges, found by matches and the
judge's survey), and agbcc_arm for ARM functions (ranges set when they're split).

Not yet (ROADMAP.md): finding ARM functions that save nothing on the stack (a split or added function is read as ARM),
ARM look-alikes/twins, the permuter's GBA weights, C++ classes and struct layouts, and GBA debug symbols.
"""

from __future__ import annotations

import json
from pathlib import Path

from ... import arch as processors
from ...arch import arm as arm_processor
from ...rom import Picked, RomError
from .. import BETA, EXPORT, ROM, Compiler, Console

MAX_SIZE = 32 << 20  # the cartridge address space (0x08000000-0x0A000000)


class GameBoyAdvance(Console):
    id = "gba"
    name = "Game Boy Advance"
    short = "GBA"
    status = BETA  # its demo builds; no real game has been split and rebuilt byte for byte yet
    arch = "arm"
    rust_deep_judge = "arm"  # gateway/src/deep_arm.rs
    big_endian = False
    mode = ROM
    layout = "luvdis"
    compilers = (
        Compiler("agbcc", "agbcc", "most Game Boy Advance games (pret's rebuild of GCC 2.95)", guess="AGBCC"),
        Compiler("old_agbcc", "old_agbcc", "some early games, and Nintendo's SDK sound and flash code"),
        Compiler("agbcc_arm", "agbcc_arm", "functions built as ARM code; the others only make Thumb"),
        # a game written partly in C++ gives that code a compiler profile of its own
        Compiler("agbcp", "agbcp (C++)", "GBA games written in C++ (agbcc's C++ frontend with STLport)"),
    )
    kits = ("own-gba",)  # another build of one of its compilers, the user's (kits/owncompiler.py)
    guides = ("arm", "gba")
    compiler_guide = "agbcc"
    m2c = "gba-gcc"  # m2c's GBA target, whose compiler defaults to gcc (seeds.m2c_target adds "-c")
    # ROM (0x08000000), EWRAM and IWRAM: words in this range are read as addresses
    ram = (0x02000000, 0x0A000000)
    demo = "demo-gba"
    demo_tools = ("agbcc", "arm-gnu", "luvdis")
    # the compiler map too: ARM has no code habits to read, so it goes by matches and the judge's survey
    own_features = frozenset({EXPORT, processors.COMPILER_MAP})
    as_flags = ("-mcpu=arm7tdmi",)
    image_ext = ".gba"
    asm_preamble = '.syntax unified\n.text\n'

    def asset_regions(self, image, *, context=None, check=lambda: None, progress=lambda _: None):
        from decompassets import gba

        return gba.regions(image, check=check)

    def asset_preview(self, data, asset, selection):
        from decompassets import gba

        return gba.preview(data, asset, selection)

    def sniff(self, head: bytes, file) -> bool:
        from . import header

        return header.is_gba(head)

    def release_key(self, rom: dict) -> str | None:
        # A game code's last letter is its region's (AXVE and AXVP: one game).
        code = rom.get("game_code") or ""
        return code[:3] if len(code) == 4 and code[:3].isalnum() else None

    def read_game(self, file, name: str = "") -> Picked:
        """The cartridge to split; a GBA ROM is at most 32 MiB, so it's read whole."""
        data = Path(file).read_bytes() if isinstance(file, (str, Path)) else bytes(file)
        if len(data) > MAX_SIZE:
            raise RomError(f"this file is {len(data) // (1 << 20)} MiB, larger than any Game Boy Advance cartridge "
                           "(32 MiB): is it another console's ROM or a padded dump?")
        from . import header

        return Picked(self.id, data, "rom.gba", header.read_info(data), False)

    def initial_compiler_ranges(self, functions: list, compiler: dict) -> list[dict]:
        """agbcc and old_agbcc only make Thumb: each run of ARM functions gets a range built with agbcc_arm, or
        their drafts and matches could never succeed. (A user's own compiler may build both: left alone.)"""
        if compiler.get("toolchain") not in ("agbcc", "old_agbcc"):
            return []
        ranges, run = [], None
        for fn in sorted(functions, key=lambda f: f.vram):
            if self.function_meta(fn)["thumb"]:
                run = None
            elif run:
                run["end"] = fn.vram + fn.size
            else:
                run = {"start": fn.vram, "end": fn.vram + fn.size, "toolchain": "agbcc_arm",
                       "flags": self.default_flags("agbcc_arm", 0)}
                ranges.append(run)
        return ranges

    def asm_reason(self, code: bytes) -> str | None:
        """The processor's reasons, and for ARM functions (told by their opening push: the callers pass no mode) the
        hand-written routines that save what they use."""
        return arm_processor.hand_written(code) or super().asm_reason(code)

    def draft_call_names(self, asm: str, name_at) -> str:
        from .jump_tables import switch_listing
        from .split import label_calls, thunk_calls

        return thunk_calls(label_calls(switch_listing(asm, name_at)), name_at)

    def split_game(self, workdir: Path, picked: Picked, *, symbols: list[str] | None = None, log=print):
        """luvdis finds the functions; the candidate pass adds the code nothing calls directly (split.py)."""
        from . import split

        return split.split_result(workdir / picked.filename, workdir, log=log)

    def function_insns(self, fn) -> int:
        return fn.n_insns if hasattr(fn, "n_insns") else fn.get("n_insns") or 1

    def function_asm(self, fn) -> str:
        return fn.asm if hasattr(fn, "asm") else fn["asm"]

    def function_meta(self, fn) -> dict:
        """The mode a function's row keeps: the judge and twins need Thumb or ARM per function, not per console."""
        from .split import _stored_mode

        return {"thumb": fn.thumb if hasattr(fn, "thumb") else _stored_mode(dict(fn))}

    def function_status(self, fn) -> str:
        return "asm" if (fn.asm_only if hasattr(fn, "asm_only") else False) else "open"

    def instruction_size(self, fn) -> int:
        return 2 if self.function_meta(fn)["thumb"] else 4

    def function_from_row(self, row):
        from .split import function_from_row

        return function_from_row(row)

    def parse_function(self, name: str, text: str, segment: str):
        from .split import parse_function

        return parse_function(name, text, segment)

    def split_function(self, fn, at: int, new_name: str):
        from .split import split_function

        return split_function(fn, at, new_name)

    def function_at(self, rom: bytes, addr: int, limit: int, name: str, **_):
        from .split import function_at

        return function_at(rom, addr, limit, name)

    def join_saved_functions(self, rows: list[dict], start: int, end: int, read):
        from .split import join_saved_functions

        return join_saved_functions(rows, start, end, read)

    def target_from_split(self, fn, resolve, big_endian: bool, gp: int):
        from ...arch.arm import ArmTarget

        return ArmTarget(fn.name, fn.vram, fn.code, fn.thumb, fn.refs or [])

    def target_from_row(self, fn: dict, cfg: dict):
        from ...arch.arm import ArmTarget
        from .split import _stored_mode

        # Resolve the mode the same way target_arch does (_stored_mode: meta, else the asm func-start macro). A
        # meta-less ARM row must not fall back to Thumb here, or its ARM bytes get disassembled as Thumb downstream.
        return ArmTarget(fn["name"], fn["vram"], fn["target"], _stored_mode(dict(fn)),
                         ArmTarget.relocs_from_json(json.loads(fn["relocs"] or "[]")))

    def target_object(self, fn: dict, cfg: dict, symbols):
        from ...arch.arm import canonical_target

        return canonical_target(self.target_from_row(fn, cfg))

    def target_arch(self, fn) -> str:
        if hasattr(fn, "thumb"):
            return "thumb" if fn.thumb else "arm"
        from .split import _stored_mode

        return "thumb" if _stored_mode(dict(fn)) else "arm"

    def link_function(self, obj: bytes, name: str, target, symbols, read):
        from ...arch import arm

        return arm.link(obj, name, target, symbols, read)

    def export_project(self, net, slug: str, out: Path, log=print) -> dict:
        from .export import export_gba

        return export_gba(net, slug, out, log=log)


GBA = GameBoyAdvance()
