---
title: KMC GCC -O2 digit formatter, quotients folded into unsigned conversions and m2c's return ladder as a switch
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 184-instruction N64 leaf that writes a float time as digit bytes (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the
project's own profile). It clamps the time at zero, then on a mode byte: `'c'` writes three digits of `(u32) t` clamped
to 999 and returns 3; `'f'` writes `mm ss cc` digits and returns 6; any other mode returns 0. The target tests
`beq $a2, 0x63` then `beq $a2, 0x66` with `move $v0, $zero` in the slot and a `j` to the epilogue: a two-case `switch`.
Each `(u32)` conversion is GCC's `lui 0x4F00; c.le.s; bc1t(l); sub.s; trunc.w.s; or 0x80000000` sequence, which m2c
writes as a `2^31` if/else ladder. The saved best was m2c's draft at 8845.

The source change, and the measured result before and after (scores, the judge used):

Written from the target (app's judge, `fast_judge.py`):

```c
s32 formatTimerDigits(f32 time, s8 *buf, u8 mode) {
    u32 v; u32 min; u32 cs;
    if (time < 0.0f) { time = 0.0f; }
    switch (mode) {
    case 'c':
        v = time;
        if (v > 999) { v = 999; }
        buf[0] = (v / 100) % 10;
        buf[1] = v / 10 - (v / 100) * 10;
        buf[2] = v % 10;
        buf[3] = 0;
        return 3;
    case 'f':
        min = (u32) time / 60;
        v = (u32) time % 60;
        cs = (u32) (time * 100.0f) % 100;
        buf[6] = 0; buf[1] = min % 10; buf[2] = v / 10; buf[3] = v % 10;
        buf[0] = (min / 10) % 10; buf[4] = cs / 10; buf[5] = cs % 10;
        return 6;
    }
    return 0;
}
```

- First typed rewrite, `buf[1] = (v / 10) % 10`: 1345. The target computes `v / 100` first and the tens digit as
  `v / 10 - (v / 100) * 10` (GCC folds `(v / 10) / 10` to `v / 100`, but `% 10` of `v / 10` takes its own multiply):
  the draft's spelling gives 450.
- The `'c'` stores in ascending order (`buf[0]`..`buf[3]`): 65. All 24 orders judged: any order with `buf[0]` first and
  `buf[1]` before `buf[2]` is 65; m2c's scheduled order (3, 1, 2, 0) 385 against the final source.
- The seconds in `v` (one pseudo for the two `%` webs) instead of a `sec` local: 0. The app's repair pass found this
  step itself on the submitted 65 (`scalar_storage_reuse`).
- From the final source, each edit undone: the `if (mode == 'c') { .. return 3; } if (mode != 'f') { return 0; } ..`
  ladder 660; `s32 arg2` with `switch (arg2 & 0xFF)` 0 (the same code); `'f'` stores in ascending order 0 (the
  scheduler orders them); `if (!(v < 1000))` 0.

From m2c's draft by the library: `return_ladder_two_case_switch` (decomp-repair #4734) 8845 -> 8325, the conversion
families to 5755, both negated `if (!(x >= 2.1474836e9f))` ladders collapsed 5760 (no gain alone), the `'c'` stores
ascending 5240. Then the step no family has: the quotient or remainder that m2c applies at every use of a converted
local belongs in its assignment, `min = (u32) t / 60U;` where the draft has `min = (u32) t;` and `(min / 60U)` at
each use. GCC 2.7.2 emits the division where the statement is, so the target's `multu` by `0x88888889` sits between the
first conversion and the second `c.le.s`. All three folds together 5240 -> 65; `% 100` alone 4600, `/ 60` alone 5650
(worse), two of them 3825. With the stores as m2c had them 450, and `prove_chain` from there 65
(`field_fill_sum_stage`) then 15 (`case_temporary_merge`). That fold is on the repair list (1797983024-551e).

Failed experiments that would otherwise be repeated:

- The brief's closer attempt under `-O3 -funsigned-char` (7085) is m2c's draft with an inline helper: the function is
  `-O2`, and its own profile is exact.
- `prove_chain --families all` from the draft stops at 6630 at the 400-variant cap: the ladder and the folds are not in
  the library, and the conversion collapses only pay with the folds.

What is controlled evidence and what is one function:

One function, every score from the app's judge; the 0 is recorded by the app. The reverts from the final source are
controlled single edits. That a quotient or remainder in the assignment lands before the next conversion is GCC's
statement order at `-O2` (observed here, not read in the compiler's source).
