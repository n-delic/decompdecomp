---
title: "A hit-box side test: flag byte with |= and range bounds computed in both arms"
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 59-instruction side test under `old_agbcc -mthumb-interwork -O2`: a centre coordinate picked by a flag bit
(`x = a->x - k` or `+ k`), a low and a high bound around it clamped at zero, and a byte of side bits (`orrs`, then
`lsls #24; lsrs #24`) tested against another object's position.

The source change, measured with the app's judge: from the m2c draft (440), the flag word as `u8` with `flags |= 1;`
and `|= 2;` (m2c wrote `u32` and plain `=`, the compiler knowing the value was zero) scores 70; then each arm of the
`if` holding the centre in a local of its own and computing both bounds gives 0. A typed rewrite reaches the same
match with the bounds written in both arms; written once after the `if` it is 60 (register rows only).

Failed experiments: declaration order changes nothing; `lo`/`hi` as `u32` is far worse (900); shifting the width into
the parameter first is worse (70 against 30).

One function only. decomp-repair rules `m2c_byte_or_accumulator_compound` and `branch_center_range_bounds_in_arms`
(RetroReversing/decomp-repair #4855) produce both steps.
