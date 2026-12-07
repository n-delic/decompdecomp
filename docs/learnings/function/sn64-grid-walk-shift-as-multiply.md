---
title: sn64 grid walk shift as multiply
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A racing game's grid walk (241 instructions, SN64 GCC 2.7.2 `-O1`): clamp a start and end cell in X and Z
(`x & (~(s16)x >> 31)` for the lower clamp, `D / 8192 + wrap` for the end), then two nested loops calling a
per-cell selector, with an outer `do { } while (flag && other)` retry. Saved best 1225 after many sessions of
scaffolded C (do-while fences, scratch arrays, goto ladders).

The source change, and the measured result before and after (scores, the judge used):

- A clean rewrite from the target's assembly (no scaffolding): 3310. Then, with fast_judge under the function's
  profile: if/else polarity as the target's branches (`racerX <= shadowX` first) 3122; `u16` wrap counters
  with `(s16)` casts where the target uses `lh` and a temporary `{ s32 t = xs - (s16)wrap; off = t << 13; }`
  1660; the inner loop as `for (x = xs; x <= xe; x++)` (the duplicated exit test is hoisted into `$fp` as
  the target does) 1055; the end falling off with `break` instead of `return 0` (the target returns the
  loaded flag, unset `$v0`) 145.
- Last step: `cellOffsetZ = (zs - (s16)racerWrapCountZ) * 0x2000;` instead of the temporary plus `<< 13`: 0.
  `<< 13` without the temporary: 760; `t * 8192` with the temporary: 145. Only the inlined product shares
  the target's one `sra` of `zs` between the subtraction and the following compare.
- decomp-repair family `shift_temp_multiply` emits that inlined product as one child.

Failed experiments that would otherwise be repeated:

`(s16)((zs - w) << 13)` 760; `t -= w` spelling 145. Earlier sessions' 1225 tuned frames with scratch arrays
under the wrong loop shapes; the frame size came right by itself once `$fp` held the hoisted inner test.

What is controlled evidence and what is one function:

One function. The shift-versus-multiply cse difference is a hypothesis, not read in the compiler source.
