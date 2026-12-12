---
title: An SN64 renderer loop matched by a literal local, inlined divisions, an in-place table add and a copy barrier
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 1,083-instruction N64 actor renderer (SN GCC 2.7.2, `-G0 -mips3 -O2`, no profile change): an outer loop over actors
and an inner `do { } while` over 0x54-byte records with a pointer handed to a dozen calls, a matrix row scaled and
twelve dot products (each an m2c sign-bias block `v = E; if (v < 0) { v += 0xFFF; } .. v >> 0xC`), a global clamped
to 0xF0 and compared with it, and a table of descriptor pointers read through an index. Saved best 1360.

The source change, and the measured result before and after (scores, the judge used):

Fast judge (fast_judge.py), confirmed by the app's judge (390, 60, 0 recorded):
1. `s32 cap = 0xF0;` and `cap` for the global's stores and its `== 0xF0`, plus m2c's
   `*(volatile s32 *)&G = (s32)(0u - (u32)G);` written `G = -G;`: 1360 -> 655. The local alone 910; the plain negation
   alone 1700. The local is a pseudo live across the loop, so it gets the saved register the target holds 0xF0 in.
2. All twenty sign-bias blocks as `(s32) (E) / 0x1000` with `v` gone: 590 -> 390. Eight or twelve alone, or `v / 0x1000`
   keeping `v` (signed_division, sign_bias_block_divide): 590. The inlined form grows the inner loop's RTL from 976 to 978
   insns, past loop.c's `threshold * savings * lifetime >= insn_count` (threshold about 61 here), so the `== 1` constant
   is no longer hoisted and is rematerialised in `$t1` inside the loop, as in the target (`loop` dump: "not desirable").
3. `t <<= 2; t += (s32)D_tab; d = *(s32 *)t;` for `d = *(s32 *)((t * 4) + D_tab);`: 455 -> 60 (from the state with steps
   1 and 2). As one expression combine folds the symbol into the load (`%lo(D_tab)($at)`) and the loop-invariant
   register that held it goes elsewhere, swapping `$s6`/`$s7`.
4. The record pointer's step `p += 0x54;` as `do { old = p; } while (0);` at the start of the latch's straight-line tail
   and `p = old + 0x54;` in place: about 17,000 -> 0. As a biv, strength_reduce's combine_givs reduced every address off
   it into new registers; the copy makes it no biv, and the one-shot loop is a sched.c barrier (the insn after a
   NOTE_INSN_LOOP_BEG depends on everything before it in the block) that keeps the latch's loads in the target's order.
   The same copy just before the step scored 60.

Each step is now a decomp-repair family (`loop_store_literal_local`, `division_operand_inline`,
`table_index_add_in_place`, `induction_copy_barrier`); each reproduces its step on the function's before state.

Failed experiments that would otherwise be repeated:

- A `goto` inner loop fixed the `1` hoist (870) but changed loop depth and so the ref weights of the dot-product temps.
- Removing the copy (`var_s0 += 0x54;` plainly): about 17,000 (givs reduced).
- `*(s32 *)(t + D_tab)` with `t` shifted in place, and other spellings of the table read: 170 or 655.

What is controlled evidence and what is one function:

One function. The loop.c threshold arithmetic and the biv/giv behaviour were read from `passes.py` RTL dumps
(`.loop` "real insns" and the movables list), so the mechanism is measured; that the four spellings are what the
original source had is a guess.
