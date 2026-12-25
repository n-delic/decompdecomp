"""Processor-specific observations for agents, in briefs and compile feedback: what the target does (its blocks, its
returns) and what a diff's mismatches have in common (the frame, registers, a delay slot). They only suggest where to
look next: the score, the match and the source don't depend on them, and a reader that isn't sure says nothing.

A processor without a reader (the `Arch` fields) gets no line."""

import re

from .. import scoring
from . import get, mips_regions

MAX_ROWS = 8192
MAX_ASSEMBLY = 2_000_000  # characters
MAX_DIFFERENCES = 8  # lines about one diff: past that an agent reads the diff itself
_MIPS_REGISTER = re.compile(r"(?<![\w$])(zero|at|v[01]|a[0-3]|t[0-9]|s[0-8]|k[01]|gp|sp|fp|ra)(?!\w)")
# A whole operand only: a relocated tail call prints its symbol (`j func_00100108`), whose digits aren't an offset
# (#246 review: int("00100108", 0) raised and failed get_function; an N64 name was rewritten to a wrong address), and
# a relocated jump inside the function its name and the offset from there (`j func_80001000+0x48`).
_DESTINATION = re.compile(r"(?:(?<=\s)|(?<=,))(0x[0-9a-fA-F]+|\d+)\s*$")
_BRANCHES = mips_regions.CONDITIONAL | {"b", "j"}
# a line of splat's assembly: /* ROM offset, address, word */ instruction
_LISTED = re.compile(r"/\*\s*[0-9A-Fa-f]+\s+([0-9A-Fa-f]{8})\s+[0-9A-Fa-f]{8}\s*\*/(.*)")


def _objdiff_mips(text, address=None):
    """objdiff prints bare register names, and branch destinations as offsets in the object's section; the ROM
    readers expect dollar-prefixed registers and destinations from the function's start (a branch of a function past
    the section's first read as one leaving it, and no block or return path was observed). One before the function
    turns negative, which no reader takes for a place in it."""
    text = _MIPS_REGISTER.sub(r"$\1", text)
    if address and mips_regions.opcode(text) in _BRANCHES and (dest := _DESTINATION.search(text)):
        text = text[:dest.start()] + hex(int(dest[1], 16 if dest[1].startswith("0x") else 10) - address)
    return text


def _objdiff_row(mark, target, candidate, addresses=(None, None)):
    """An objdiff row in the ROM judge's terms: bare registers get their dollar, and an operand mismatch ("i", all
    objdiff says) becomes "r" or "s" when only registers or stack offsets differ, as scoring marks ROM rows; the
    register-chain and stack-frame readers look for those (#246 review: they never fired on project diffs)."""
    target, candidate = _objdiff_mips(target, addresses[0]), _objdiff_mips(candidate, addresses[1])
    if mark == "i" and target != candidate:
        (op_a, _, ops_a), (op_b, _, ops_b) = target.partition(" "), candidate.partition(" ")
        if op_a == op_b:
            mark = scoring.operand_marker(ops_a.strip(), ops_b.strip())
    return mark, target, candidate


def _listing(assembly):
    """(the first instruction's address, every instruction's text) of splat's assembly; no text when it isn't that,
    or has a hole: destinations are counted from the first instruction."""
    found = [_LISTED.search(line) for line in assembly.splitlines()]
    lines = [(int(m[1], 16), " ".join(m[2].split("#", 1)[0].split())) for m in found if m]
    start = lines[0][0] if lines else 0
    whole = all(at == start + i * mips_regions.INSTRUCTION_BYTES for i, (at, _) in enumerate(lines))
    return start, [text for _, text in lines] if whole else []


def _target_lines(reader, code, function, start=0):
    """What the target's own instructions show, whatever the candidate."""
    lines = []
    if reader.instruction_regions and (graph := reader.instruction_regions(code, function, start)):
        if len(graph["successors"]) > 1:
            lines.append(f"Target partitions into {len(graph['successors'])} control-flow blocks "
                         f"with {len(graph['dependencies'])} explicit within-block register dependencies.")
    if reader.source_return_paths and (paths := reader.source_return_paths(code, function, start)):
        exits = paths["exits"]
        known = sum(not item["ambiguous"] and item["definitions"][0] >= 0 for item in exits)
        lines.append(f"Observed {len(exits)} return site(s); {known} have a single explicit reaching definition of $v0 "
                     "(not a call's result, nor an instruction this doesn't read).")
        if paths["tail_calls"]:
            lines.append(f"{paths['tail_calls']} tail call(s) leave the function: what those return is the callee's.")
        if reader.source_return_contract and (result := reader.source_return_contract(code)):
            lines.append("A straight-line value reaches $v0 at return; check callers before inferring the C return type.")
            if result["loaded"]:
                lines.append("That value comes from a load and may be scratch state rather than a consumed return value.")
    return lines


def diff_lines(processor, rows, *, candidate=None, target=None, relocated=(), big_endian=True, objdiff=False,
               addresses=(None, None), function=None, assembly=None, target_facts=True):
    """Bounded observations from a complete scored diff. Missing readers simply add no advice. An objdiff diff
    (project mode) passes `addresses`: where the target's and the build's functions start in their sections.
    `function`: its name in the rows, which tells a tail call from a jump inside it.

    The target's blocks and return paths are read from `assembly` (splat's) when there is one, because the ROM judge's
    rows drop where a relocated jump inside the function goes; else from the rows. `target_facts=False` leaves them
    out, for a brief that has them from assembly_lines."""
    reader = get(processor)
    if (not rows or len(rows) > MAX_ROWS
            or any(not isinstance(row, (list, tuple)) or len(row) != 3
                   or any(not isinstance(cell, str) for cell in row) for row in rows)
            or not any(row[0] != " " for row in rows)):
        return []
    if objdiff and processor == "mips":
        rows = [_objdiff_row(*row, addresses) for row in rows]
    lines = []
    if reader.stack_layout:
        stack = reader.stack_layout(rows)
        if stack["frame_delta"]:
            lines.append(f"Stack frame: target {stack['target_frame']} bytes, candidate {stack['candidate_frame']} bytes; "
                         "saved-register slots and local operands may have different shifts.")
    if reader.stack_frame_growth and (growth := reader.stack_frame_growth(rows)):
        lines.append(f"Frame adjustments and saved-register offsets consistently differ by {growth} bytes.")
    if reader.repair_search_hints:
        hints = reader.repair_search_hints(rows, function)
        for chain in hints["register_chains"]:
            lines.append("Register mismatch chain: " + " → ".join(chain) + ".")
        if hints["branch_target"]:
            lines.append("Branch destinations differ; inspect control flow before changing register allocation.")
        if hints["delay_slot"]:
            lines.append("A changed instruction occupies a transfer's delay slot; inspect it with that transfer.")
    if reader.argument_register_evidence and candidate is not None and target is not None:
        evidence = reader.argument_register_evidence(candidate, target, relocated, big_endian)
        if evidence:
            kind, shift, positions = evidence
            lines.append(f"Observed {kind} argument-register positions {', '.join(str(p) for p in sorted(positions))} "
                         f"shift by {shift} register(s) from candidate to target; verify the calling convention.")
    lines = lines[:MAX_DIFFERENCES]
    if target_facts:
        start, code = _listing(assembly) if assembly and len(assembly) <= MAX_ASSEMBLY else (0, [])
        if not code:
            start, code = 0, [row[1] for row in rows if row[1]]
        lines += _target_lines(reader, code, function, start)
    return (["", "Processor observations (advisory; these do not prove a source rewrite or a C return type):"]
            + ["- " + line for line in lines]) if lines else []


def assembly_lines(processor, assembly, *, objdiff=False, address=None, function=None):
    """The blocks and return paths of a function's target assembly, for its brief; objdiff's (project mode) with
    `address`, where the function starts in its section. `function`: as in diff_lines."""
    if not isinstance(assembly, str) or not assembly or len(assembly) > MAX_ASSEMBLY:
        return []
    if objdiff and processor == "mips":
        start, code = 0, [_objdiff_mips(line, address) for line in assembly.splitlines() if line.strip()]
    else:
        start, code = _listing(assembly)
    lines = _target_lines(get(processor), code, function, start)
    return ["", "### Processor observations (advisory)", *lines,
            "Register state alone does not establish a C return contract or authorize changing a prototype."] if lines else []
