---
title: KMC GCC -O2 per-slot record sync, one local per clamp limit and the arms' shared value computed once
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 455-instruction N64 update loop (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`): for each of eight `s16` slots it
copies state between a 0x8B4-byte state record and a 0x2C8-byte output record. It runs two float clamps
(`d = s - p[0]; if (d > 0) { d *= m / p[1]; if (m < d) d = m; } else ...`), blending each into a field and passing it to
a rotate call. It also transforms four points, counts equal halfword group ids in an `s16 counts[4]` frame array, picks
the largest, and updates flag bits.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (fast_judge, then compile_and_diff for the 0):

- m2c draft: 7309. Typed rewrite from the target (records with pads, `s16` counters, `s16 counts[4]`, `f32 sum[3]`, the
  table read as `D_tab[D_idx[st->b]]`): 2870.
- The first compare written in the target's load order (`st->f68C > st->f8A4`; the target loads 0x68C first), and one
  variable for the difference and the clamped result (`d = d * (m / p[1]); if (m < d) d = m;`, not a separate
  result local): 2445.
- One block-local limit per clamp arm (`f32 m0 = p[2];` ... `f32 m3 = -p[8];`) in place of one function-level `m`: 1175.
  With one pseudo the four arms share a register, so jump2 cross-jumps the first arm's `nop; nop; bc1tl; mov.s` tail
  into the second's and the target's own pair goes missing. The target holds the limits in `$f2`, `$f6`, `$f6` and `$f2`.
- The inner counting loop given its own counter, not the transform loop's: 930.
- `t = (rec->group >> 15) * 2; if (rec->group & 0x4000) rec->b = t + 1; else rec->b = t;` in place of the expression
  written in each arm: 25. A word local is needed (`int`, `s32` and `u8` give 25; `s16` and `u16` give 590).
- `counts[best] < counts[k]` written `counts[k] > counts[best]`: 0.

From the 2870 rewrite the library alone reaches 0 once it has the new rule: `function_local_block_decl` 1200,
decomp-repair rule `arm_store_shared_value_local` (#4702) 295, `loop_counter_block_scope` 50, `comparison_sides` 0.
Without that rule it stalls near 955.

Failed experiments that would otherwise be repeated:

For the last register swap in the max search, swapping the `best`/`k` declarations, `for (best = 0, k = 1; ...)`,
or reusing another counter did nothing (25, or worse). Only the mirrored comparison worked.

`sibling_block_local_split` splits only the last of the four blocks (1750). No single further split improves it, so a
one-step search stops there.

From the draft, prove_chain (2200 judged) reaches only 4760: no family retypes m2c's `s32 sp10` (accessed at
`(i << 16) >> 15` byte offsets) as the target's `s16` array (that edit alone is 7309 -> 5635). Both gaps are on the
repair list.

What is controlled evidence and what is one function:

Each step above was judged alone on the previous source, in this one function. The `int` versus 16-bit width of the
hoisted local was a controlled comparison (five types, same source otherwise).
