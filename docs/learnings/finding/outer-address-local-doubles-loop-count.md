---
title: outer address local doubles loop count
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 task (441 instructions, gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g): set up a puff object, then
`for (;;)` with an inner `for (i = 0; i < 4; i++)` loop whose calls take the address of a field of an effect object.
The last difference: the target reloads `32.0f` (and `3.0f`) inside the outer loop, the candidate kept `32.0f` in
`$f20` across the loop.

The source change, and the measured result before and after (scores, the judge used):

`Vec3 *at = &shadow->pos;` before the outer loop, used only in the inner loop's two calls, replaced by
`&shadow->pos` at each call: 645 -> 0 (fast_judge, confirmed by compile_and_diff). The loop dump explains it:
`&shadow->pos` becomes an inner-loop invariant, moved out of the inner loop (moved_once), then moved again by the
outer loop, and `move_movables` doubles `insn_count` ("halved since already moved") for every later movable. With
the doubled count, `threshold (51) * lifetime (10) < insn_count` and the `32.0f` load stays in the loop. Measured:
adding real instructions to the loop flips the decision between 254 and 264 insns (threshold 51). decomp-repair family
`outer_address_local_inline` writes this rewrite.

Failed experiments that would otherwise be repeated:

Reordering the three glow stores and every operand order of `x + 32.0f + y / 3.0f` (7x7 forms x 6 orders), a static
inline helper for the glow update, goto loop instead of `for (;;)`: none stops the hoist (best 1235 with relocs).

What is controlled evidence and what is one function:

One function; the threshold numbers come from loop dumps of this function (passes.py). Separately: two globals here
had no relocations in the target, so `#define D_80127970 ((s32 *)0x80127970)` style raw addresses scored better
(1235 -> 635); the third (`gLinkedActors`, an address held in a register) had to stay a symbol.
