---
title: a masked slot local as s16 gives the target's register copy, and per-arm store read-backs (KMC GCC 2.7.2 -O2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

A 466-instruction N64 actor marker update. It reads a group nibble and a slot nibble from one word. A slot below 8
reads a racer record; a slot of 8 or more reads a second position table, with stride 0x174 and a byte flag at +0x6A.
Either way it projects the position through the group's 3x3 matrix (`mulMat3Vec3`), converts it to two halfword
fields with `(u32)` conversions (the `c.le.s 2^31; sub.s; trunc.w.s; or 0x80000000` pattern), and tests the
converted values against bounds. The same block is written twice in the source. Its saved best was m2c's draft at
9120.

Edits, each judged with the app's judge (`fast_judge.py`, then `compile_and_diff`):
- A typed rewrite from the target (records for the actor, both tables and the slot table, `if`/`goto draw` for the
  draft's gotos): 9120 -> 4810 at the first compile.
- The slot count as `extern volatile u16` (`lhu; sll; sra`), as a matched sibling declares it: 4410.
- The second table read as a global array, `D[i].pos[0]` (the target's `lui $at; addu $at, idx; lwc1 %lo(D)`), not
  through a pointer; a word temporary for the converted x; and `(group == 0) ? y - 0x6E : y` with that arm first. 2950,
  2590 and 2440 alone, 2080 together.
- `s16 slot;` for `slot = actor->w & 0xF;`. The target has `andi $a0, $v0, 0xF; addu $a1, $a0, $zero`: the
  halfword local and the masked word are two registers joined by a copy. The `slot < 8` path reads the copy, and the
  else path's `slot - 8` reuses the masked word. 2080 -> 1820. `s8` with the else path re-reading the field also gave
  1820; `u8`, `u16` and a second `s32` copy variable gave 2020 to 2430.
- Each mirror arm stores x and reads it back, `if (m) { a->x = (u32) (..); fx = a->x; } else { ..same.. }`, not one
  store after the join: 1820 -> 470. The dumps show why. With the store and conversion after the join, sched1 moves
  the `sll; sra; mtc1; cvt.s.w` into the next float block's hazard slots. In the target they end each arm, and
  jump2's cross-jump merges the identical tails afterwards: reorg puts the `sh` in the jump's slot, and the label
  falls after it. One `sh` after the join, a ternary, or an `s16` local (which adds `move`s) are all worse.
- The slot table's pointer (or its `s16` field in a local) taken before the racer record's pointer,
  `as = &S[slot]; rec = &R[slot]; if (as->active == 0)`: 470 -> 0. Sched1 keeps that block in source order, so the
  0x8B4 product must come before the 0x2C8 one.

The library: from 1820, `branch_value_run_sink` twice and `temporary_hoist_block` reach 0, and from my 4810 rewrite
the families reach 655 within 1200 judged variants. The step no family offered was the `s16` slot: decomp-repair rule
`masked_word_local_halfword_copy` (#4745). With it, prove_chain goes from 2080 to 0.

Failed: retyping the other masked nibble (the group) as `s16` (2948), the record pointer after the test (2790 to
3300), no record pointer (5255), bitfields for the two nibbles (2115).

Controlled: each score above is one edit judged against its parent. The compiler explanations (sched1 order,
jump2 cross-jumping) come from this function's `-dS`/`-dj` dumps. One function.
