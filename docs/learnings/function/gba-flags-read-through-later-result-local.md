---
title: A GBA state word read into the later call-result local, then copied (10 -> 0)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: an actor tick (126 instructions) that
clears velocity words from `ldr`-tested state bits (`lsls #28; lsrs #31`, `lsls #26`), then calls a probe whose result
goes through `r1`. The project's `old_agbcc -mthumb-interwork -O2`. The only two differing rows were `ands r1, r0` for
the target's `ands r0, r1` after the second `ldr` of the state word.

The source change, and the measured result before and after (scores, the judge used): m2c draft 900 under the
project default. A typed rewrite (two names for the parameter, the flag byte as `u8` with shift tests, one shared
`store:` label for the second word) judged 10. `flags = o->state;` -> `r = o->state; flags = r;`, `r` being the local
that later takes the probe's result: 0 on the app's judge. decomp-repair rule `member_load_through_later_result_local`
(RetroReversing/decomp-repair#5111) makes that child; `prove_chain.py --families all` found none before it.

Failed experiments that would otherwise be repeated: `0x808 & flags`, `0x1010 & flags`, `u32 flags` and `!= 0` all
stayed at 10. One-bit bit-field members for the flag byte give `movs #8; ands`, not the shifts.

What is controlled evidence and what is one function: one function; the pair of scores (10 and 0) differs by the one
edit.
