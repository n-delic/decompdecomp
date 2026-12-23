---
title: A scaled parameter converted before a wrapped angle's negative test is a local set before the if (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

An 80-instruction N64 heading routine (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`): an angle reduced `% 384`
and wrapped if negative, then a second parameter scaled and clamped. The target converts and multiplies the second
parameter before the wrap's `bgez`, the last `mul.s` in its delay slot.

Source change, from m2c's draft (exact judge, `fast_judge`): 1285 -> 0 with three edits together: `t = (s32) X; G = t % 384;`
instead of `t = (s32) X % 384; G = t;`, `h = (f32) p * A;` set before `if (G < 0)` and used as `(s32) (h * 0.5f)`,
and the test and wrap written on the global. The split dividend alone gives 1185, the early product on the temporary
155, both 55 (register rows: `$v1` for the target's `$a0`). decomp-repair rule `wrapped_remainder_scaled_hoist`.

One function; the individual scores are controlled edits on that function.
