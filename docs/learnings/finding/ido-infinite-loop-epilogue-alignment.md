---
title: IDO aligns the dead epilogue after an infinite loop to 32 bytes of its section
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0
evidence: controlled
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

Two N64 OS-thread entry functions (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`) that end in
`while (1) { ... }` or `for (;;);`. IDO still emits the unreachable epilogue (`lw $ra; addiu $sp; jr $ra; nop`) after the
loop's `b`, and pads with `nop`s so that epilogue starts on a 32-byte boundary counted from the start of the
object's `.text`. The number of nops therefore depends on where the function sits in its translation unit, not on
its C.

The source change, and the measured result before and after (scores, the judge used):

Controlled: the same C compiled after a predecessor function of growing size (`compile_snippet.py`'s compile path).
With the function at section offset 0, 4, 12, 20, 28 (mod 32) the loop's `b` is followed by 8, 7, 5, 3, 1 nops
(delay slot included) and the epilogue always lands at a multiple of 0x20. One target (vram = 4 mod 32) has 7 and
judged 100 standalone (one extra nop); the other (vram = 28 mod 32) has 1 and judged with 7 extra nops. At their
real offset mod 32 both compile instruction for instruction to the target.

Failed experiments that would otherwise be repeated:

`while (1)`, `for (;;)`, `do {} while (1)`, `goto` loops, `void`/`s32` return types and prototype changes: none moves
the padding. No C spelling fixes it; only the function's real placement does.

What is controlled evidence and what is one function:

The alignment rule is controlled (one function, many offsets). That the original file started on a 32-byte boundary
is inferred from the two targets agreeing. Such a function matches only with its real, matched predecessors as
compiler context (`app/predecessor_context.py`); never invent padding or dummy functions for it. Note the function
as a placement blocker and move on.

Seen again under `ido-5.3 -O1 -mips1 -G 0` (2026-12-18): a 501-instruction graphics-thread loop judged 100 standalone
with one missing nop before the dead epilogue (target epilogue at a multiple of 0x20; the function starts at 28 mod
32). The same snippet test (a predecessor of growing size) moved the nops the same way at -O1. Its immediate
predecessor is unmatched and the 32-aligned start of its file is ten functions back, beyond `predecessor_context`'s
four, so it stays a placement blocker.

Seen again and matched (2026-12-20, `ido-5.3 -O1 -mips1`): a 672-instruction fault thread starting at 16 mod 32, exact
but four extra nops; its three predecessors were matched and contiguous and the first sits at 0 mod 32, so their
matched C in front of the candidate made it byte-identical (400 -> 0). Check the predecessors before releasing such a
function: the Deep Permuter now offers that unit itself (`app/predecessor_units.py`) whenever the target ends in a
dead epilogue (docs/learnings/function/ido-fault-thread-frame-pads-and-predecessor-context.md).

A 45-instruction thread entry of the same game (same profile, also 100 for this one nop) settles the boundary at 32,
not 16: with its matched 236-byte predecessor as compiler context the epilogue moved to the next 32-byte boundary
(4 nops too many, 400). The 32-aligned start of its file lies before an open 2,688-byte function, so it is a placement blocker too.

Matched (2026-12-20): that 45-instruction thread entry judged 0 with all six matched predecessors back to the
32-aligned start in front, once `predecessor_context` allowed eight functions and the lane joined the files
(docs/learnings/function/ido-thread-entry-file-start-six-predecessors-back.md). Look for the nearest matched predecessor
at 0 mod 32, not only the nearest three.
