---
title: Keep the smaller magnitude: ternary fabs compare with a store in each arm
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
A 185-instruction N64 per-object loop, gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (the function's profile had no
`-g`). It keeps whichever of a float and that float minus or plus a limit has the smaller magnitude: `c.le.s`,
`mov.s`, `bc1t`, `neg.s`, then `mov.s` into the same saved register from either of two others.

The source change, and the measured result before and after (scores, the judge used):
`a = d; b = d - limit(); if (ABSF(a) < ABSF(b)) { d = a; } else { d = b; }` with `ABSF(x)` as
`((x) >= 0.0f ? (x) : -(x))`, the mirrored arm `b = d; a = d + limit();`, one statement a line, and `-d` written in
both later comparisons instead of `t = -d;`. The app's judge: 4148 recorded, 0 with `-g`.

Failed experiments that would otherwise be repeated:
A `static inline` helper returning the smaller value left the result in `$f0` first. Block locals in each arm kept
`b` in an unsaved register; one `a`, `b` pair at function scope was needed. Without `-g`: 640.

What is controlled evidence and what is one function:
One function. The rules `fabs_ladder_magnitude_select` and `negated_copy_into_both_arms` (decomp-repair) cover it.
