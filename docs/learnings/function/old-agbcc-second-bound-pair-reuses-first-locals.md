---
title: Two random-between-bounds blocks share their two bound locals (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A GBA function (86 instructions, `old_agbcc -mthumb-interwork -O2`) picks two values between two pairs of `u16`
bounds: `if (a < b) x = mod(rand(), b - a) + a; else if (b < a) x = mod(rand(), a - b) + b; else x = a;`, twice.
m2c reused the first block's high-bound local as the second block's low bound and invented a new local for the second
high bound (register rows only: `r5/r6` in the target in both blocks).

The source change, judged with the app's judge: read the second pair into the first block's two locals, and stage
each arm's difference in a block-local `int`. Each alone is worse (305 -> 565 sharing locals, 305 -> 835 staging
the difference); together 0. Library rule `thumb_second_bound_pair_shared_locals` (decomp-repair #4832) does both in
one child. A clean rewrite also needs the differences declared in each arm: one function-level `d` gave 165 where
block-local ones gave 55.

Failed: `--families all --max-judged 0` from the saved draft (972 children, none better); fresh locals for the second
pair (1320, 905 with the staged differences).

Controlled: the rule's child from the saved draft judges 0. One function.
