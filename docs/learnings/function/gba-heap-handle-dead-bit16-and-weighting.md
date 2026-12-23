---
title: A GBA heap handle resolved in place, a skipped-block cse flag and weighting wraps
kind: function
compiler: old_agbcc -mthumb-interwork -O2 -fno-cse-skip-blocks
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 68-instruction Thumb object setup: a `u16 *` heap handle resolved in place (`ldrh r4, [r4]; adds r4, r4, r0`), two
"set animation if different" blocks, a flag, two callbacks stored and one called through `bl _call_via_r1`.
old_agbcc, `-mthumb-interwork -O2 -fno-cse-skip-blocks` (this function only; the project default is `-O2`).

The source change, and the measured result before and after (scores, the judge used):

- Dead `if (p & 0x10000) base = 0;` between the u16 load and `p += base`: the load stays in the handle's register
  (10 -> 0 in the final shape). The other spelling, `p = 0`, scores 65 here: the handle gets another register.
- `-fno-cse-skip-blocks`: 15 -> 0 (three rows where the copy of the handle and the handle swap registers).
  `-fno-rerun-cse-after-loop` alone also gives 15.
- `do {} while (0)` around the first animation block, the first callback store (once), the second and the call
  (twice each) raises `a`'s global-allocation priority.

Failed experiments that would otherwise be repeated:

Under plain `-O2` none of the do-while, variable-reuse or inline-helper variants tried got below 15.
`prove_chain.py --families all` from the source without any wrap stops at 30.

What is controlled evidence and what is one function:

One function, judged by the app's judge. The dead-bit test is also a shipped rule
(`thumb_handle_resolve_bit16_guard`, and `..._zero_base` in decomp-repair #4798).
