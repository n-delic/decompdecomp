"""The processors decompdecomp reads: one module each (mips.py, ppc.py, ppc64.py, x86.py, arm.py) with what depends on the
processor alone, whatever the console: the relocations a match ignores the bits of, how capstone disassembles it,
how to tell code no compiler makes, and which of decompdecomp's readers exist for it.

A console names its processor (consoles/: `arch = "mips"`). The shared code asks the processor here instead of
comparing names: a processor without a reader for a feature (the compiler map, say) leaves that feature out, so
the feature shows as missing on that console, not as an `if` somewhere in the engine.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import (
    arm,
    mips,
    mips_assets,
    mips_call_hints,
    mips_callsites,
    mips_code_recovery,
    mips_debug,
    mips_drafts,
    mips_fields,
    mips_hazards,
    mips_immediates,
    mips_learning_tags,
    mips_local_storage,
    mips_object_drafts,
    mips_pointer_lifetime,
    mips_regions,
    mips_return_paths,
    mips_returns,
    mips_search,
    mips_shape,
    mips_source_recovery,
    mips_source_symbols,
    mips_stack,
    mips_tail_dispatch,
    mips_tools,
    ppc,
    ppc64,
    x86,
    x86_fields,
)

# What decompdecomp's readers can do with a processor's code (each is a module of its own that reads MIPS, and some
# x86):
COMPILER_MAP = "compiler_map"  # which compiler built each part of a game (compilermap.py)
CODE_HABITS = "code_habits"  # compilermap.quirks reads this processor's code for habits that rule a compiler out
CLASSES = "classes"  # C++ classes from the vtables constructors store (classes.py; x86: from field_accesses' facts)
BOUNDARIES = "boundaries"  # cutting a function where an agent says it really ends (engine/editing.py, rom/split.py)
STRUCTS = "structs"  # struct layouts from the loads and stores through pointers (structs.py, Arch.field_accesses)


@dataclass(frozen=True)
class Arch:
    id: str  # the name ELF objects and the projects table use: "mips", "ppc", "x86", "arm"
    name: str
    capstone: dict[bool, tuple[int, int]]  # big-endian? -> capstone's (architecture, mode)
    reloc_masks: dict[int, tuple[int, int, int]] = field(default_factory=dict)  # see elfobj.mask_relocs
    # why a function's code can't come from a compiler, or None: (code, big_endian, **the console's facts)
    asm_reason: Callable[..., str | None] | None = None
    # its asm_reason needs the console's facts (MIPS: which registers carry arguments depends on the console's ABI,
    # the PS2's EABI passes them in t0-t3 too), so unknown-console objects use only padding_reason
    asm_needs_console: bool = False
    features: frozenset[str] = frozenset()
    # what a function does with pointers, for structs.py: (vram, code, relocs, big_endian=, datum=) -> structs.Facts
    field_accesses: Callable[..., Any] | None = None
    # the float constants a diff row's instruction loads from data by address: text -> [(address, "f" | "d")], so
    # the diff can show their values (forkengine)
    float_operands: Callable[[str], list[tuple[int, str]]] | None = None
    # the floats a function builds in a register from immediates, from its scoring.Insn rows: {row: 32 bits}
    # (MIPS: lui/ori/mtc1), so another release's C can take this release's floats (app/regional_adapt.py)
    built_floats: Callable[[list], dict[int, int]] | None = None
    # what C change could turn one instruction into another (target's text, compiled text) -> a hint tuple, for
    # the search that edits the other release's C where the releases differ (app/regional_edits.py; MIPS)
    edit_hint: Callable[[str, str], tuple | None] | None = None
    build_tool_paths: Callable[[Any], list[Any]] | None = None
    # a decompiler's draft of a method shown as `Class::method`, with `this` (x86: Ghidra's, `this` in ecx):
    # (draft, function's address name, class, name, role, found from) -> the draft, or None (forkengine)
    method_draft: Callable[..., str | None] | None = None
    # variants of it capstone can't decode (Console.cpu_variant) -> their own reader: (code, big_endian) ->
    # [(offset, mnemonic, operands)], for scoring's diffs (MIPS: the PSP's Allegrex, read by rabbitizer)
    # Uniform saved-register/frame shifts in scored instruction pairs, for bounded padding hypotheses.
    stack_frame_growth: Callable[..., int | None] | None = None
    called_code_extent: Callable[..., int | None] | None = None  # bounded framed direct-call recovery for ROM splits
    boundary_instruction: Callable[..., dict] | None = None  # original-word control-flow facts for review
    source_operand_changes: Callable[..., list] | None = None
    source_switch_blocks: Callable[..., dict] | None = None
    source_recovery_hints: Callable[..., list] | None = None
    source_extra_narrowing: Callable[..., list] | None = None
    source_private_abi: Callable[..., dict | None] | None = None
    source_pointer_lifetime: Callable[..., list] | None = None
    source_pointer_snapshot: Callable[..., bool] | None = None
    repair_search_hints: Callable[..., dict] | None = None
    # (asm, name) -> {shape: the words matching evidence uses for it}: which docs/learnings entries a brief shows
    # (app/learnings_relevance.py). Without it a function is matched by its compiler, instructions and last diff only.
    learning_tags: Callable[..., dict] | None = None
    source_return_paths: Callable[..., dict | None] | None = None
    source_return_contract: Callable[..., dict | None] | None = None
    # each call of a function in a caller's assembly and whether the caller reads its result: (asm, name, before,
    # after) -> [site dicts] (app/call_evidence.py, get_callers; MIPS only, the others ROADMAP)
    call_sites: Callable[..., list] | None = None
    # what a function takes and reads through its arguments, from its code and recorded real calls:
    # (asm, [recordings]) -> hints dict (app/call_hints.py; MIPS only, and only where a console records calls)
    call_hints: Callable[..., dict] | None = None
    # the result type a draft's exits suggest: 'value', 'tested', 'void' or None (app/draft_return_type.py; MIPS only:
    # x86/PPC/ARM have no reader yet, ROADMAP)
    return_contract: Callable[[str], str | None] | None = None
    source_stack_call_store: Callable[..., bool] | None = None
    source_local_storage: Callable[..., dict | None] | None = None
    source_scalar_destination: Callable[[str], str | None] | None = None
    source_hazard_rows: Callable[..., bool] | None = None
    source_tail_branch: Callable[..., dict | None] | None = None
    source_tail_dispatch: Callable[..., dict | None] | None = None
    source_symbol_bindings: Callable[..., list] | None = None
    initial_draft_evidence: Callable[..., dict] | None = None
    stack_layout: Callable[..., dict] | None = None
    instruction_regions: Callable[..., dict | None] | None = None
    boundary_reason: Callable[..., str | None] | None = None
    variants: dict[str, Callable[[bytes, bool], list[tuple[int, str, str]]]] = field(default_factory=dict)
    # whether a block of code is all this processor's alignment padding — its nop/filler: (code, big_endian) -> bool
    is_padding: Callable[[bytes, bool], bool] | None = None
    # whether this code's last instruction has a delay slot, so the next word belongs to the function (MIPS):
    # (code, big_endian) -> bool. Architectures without delay slots leave it None.
    ends_in_delay_branch: Callable[[bytes, bool], bool] | None = None

    asset_flow: Callable[..., dict] | None = None  # block-local calls and buffer accesses for ROM Explorer

    gcc_register_aliases: Callable[[int], tuple[str, ...]] | None = None
    # the register names in a diff row's text, as this processor's disassembly writes them: the search's register
    # clues (app/allocation_evidence.py) compare rows with these blanked
    register_names: re.Pattern | None = None
    object_functions: Callable[..., dict] | None = None  # explicit private procedure metadata missing from .symtab
    object_placeholders: Callable[..., dict] | None = None  # proven unused inline-return stubs
    split_immediates: Callable[[bytes, bool, set[int]], set[int]] | None = None
    padding_reason: Callable[..., str | None] | None = None  # padding-only targets, without console or ABI facts
    object_draft_assembly: Callable[..., str | None] | None = None  # exact object instructions for draft generation
    # (stores, data addresses) a function's mnemonics and (offset, type, address) relocations show, so a donor that
    # touches memory another way is not tried (app/donor_shape.py); None: no gate for this processor yet
    access_shape: Callable[[list[str], list], tuple[int, int]] | None = None


_MIPS_REGISTERS = re.compile(r'\$[A-Za-z0-9]+\b')
_ARM_REGISTERS = re.compile(r'\b(?:r(?:1[0-5]|\d)|s[blp]|fp|ip|lr|pc)\b')
_PPC_REGISTERS = re.compile(r'\b(?:[rfv](?:3[01]|[12]\d|\d)|cr[0-7]|sp|rtoc)\b')
_X86_REGISTERS = re.compile(r'\b(?:[re]?(?:ax|bx|cx|dx|si|di|bp|sp)|[abcd][lh]|[sd]il|[bs]pl|r(?:1[0-5]|[89])[dwb]?|[xyz]mm\d+)\b')

ARCHES = [
    Arch("mips", "MIPS", mips.CAPSTONE, mips.RELOC_MASKS, mips.asm_reason, True,
         frozenset({COMPILER_MAP, CODE_HABITS, CLASSES, BOUNDARIES, STRUCTS}), mips_fields.read_facts, called_code_extent=mips_code_recovery.called_extent, padding_reason=mips.padding_reason, access_shape=mips_shape.access_shape, gcc_register_aliases=mips.gcc_register_aliases,
         asset_flow=mips_assets.read, source_local_storage=mips_local_storage.read, source_scalar_destination=mips_local_storage.scalar_destination, initial_draft_evidence=mips_drafts.read, source_hazard_rows=mips_hazards.rows_witness, source_return_paths=mips_return_paths.read, return_contract=mips_return_paths.contract, call_sites=mips_callsites.sites, call_hints=mips_call_hints.summarize, source_return_contract=mips_returns.result, source_stack_call_store=mips_returns.stack_call_store, repair_search_hints=mips_search.read, learning_tags=mips_learning_tags.read, object_functions=mips_debug.functions, object_placeholders=mips_debug.placeholders, instruction_regions=mips_regions.read, build_tool_paths=mips_tools.build_paths, stack_frame_growth=mips_stack.frame_growth, stack_layout=mips_stack.repair_layout, source_operand_changes=mips_source_recovery.operand_changes, source_extra_narrowing=mips_source_recovery.extra_narrowing, source_private_abi=mips_source_recovery.private_abi, source_pointer_lifetime=mips_pointer_lifetime.read, source_pointer_snapshot=mips_source_recovery.pointer_snapshot_order, source_switch_blocks=mips_source_recovery.blocks, source_recovery_hints=mips_source_recovery.recovery_hints, source_tail_branch=mips_source_recovery.tail_branch, source_tail_dispatch=mips_tail_dispatch.read, source_symbol_bindings=mips_source_symbols.bindings, boundary_reason=mips.boundary_reason, boundary_instruction=mips.boundary_instruction, built_floats=mips.built_floats, edit_hint=mips.edit_hint, variants={mips.ALLEGREX: mips.allegrex_lines},
         is_padding=mips.is_padding, ends_in_delay_branch=mips.ends_in_delay_branch, split_immediates=mips_immediates.split_immediates,
         object_draft_assembly=mips_object_drafts.assembly, register_names=_MIPS_REGISTERS),
    Arch("ppc", "PowerPC", ppc.CAPSTONE, ppc.RELOC_MASKS, ppc.asm_reason, is_padding=ppc.is_padding,
         register_names=_PPC_REGISTERS),
    Arch("ppc64", "PowerPC64", ppc64.CAPSTONE, ppc64.RELOC_MASKS, ppc64.asm_reason, features=frozenset({BOUNDARIES}), is_padding=ppc.is_padding,
         register_names=_PPC_REGISTERS),
    Arch("x86", "x86", x86.CAPSTONE, x86.RELOC_MASKS, features=frozenset({CLASSES, STRUCTS}),
         field_accesses=x86_fields.read_facts, float_operands=x86.float_operands, method_draft=x86.method_draft, is_padding=x86.is_padding,
         register_names=_X86_REGISTERS),
    Arch("x86_64", "x86-64", x86.CAPSTONE_64, x86.RELOC_MASKS_64, is_padding=x86.is_padding,
         register_names=_X86_REGISTERS),
    Arch("arm", "ARM", arm.CAPSTONE, arm.RELOC_MASKS, arm.asm_reason, features=frozenset({BOUNDARIES}), is_padding=arm.arm_is_padding,
         register_names=_ARM_REGISTERS),
    Arch("thumb", "Thumb", arm.THUMB_CAPSTONE, arm.THUMB_RELOC_MASKS, arm.asm_reason,
         features=frozenset({BOUNDARIES}), is_padding=arm.thumb_is_padding, register_names=_ARM_REGISTERS),
]
_BY_ID = {a.id: a for a in ARCHES}
UNKNOWN = Arch("", "an unknown processor", {})


def get(arch_id: str | None) -> Arch:
    """The processor by its id; one decompdecomp has no reader for (a public decomp's) has no features."""
    return _BY_ID.get(arch_id or "", UNKNOWN)


def reloc_masks() -> dict[tuple[str, int], tuple[int, int, int]]:
    """(arch, relocation type) -> (byte offset from r_offset, length, bitmask to clear), for every processor."""
    return {(a.id, kind): mask for a in ARCHES for kind, mask in a.reloc_masks.items()}


def capstone_modes() -> dict[tuple[str, bool], tuple[int, int]]:
    """(arch, big-endian) -> capstone's (architecture, mode), for every processor."""
    return {(a.id, big): mode for a in ARCHES for big, mode in a.capstone.items()}
