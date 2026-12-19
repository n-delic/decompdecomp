---
title: Reuse paired triangle RGB565 component homes
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-19
---

Two native triangle switch arms decoded RGB565 into local halfwords and
packed red and green into output vertices. The second arm used different
locals for the first red, first green and second red. Matching the first
arm's locals for all three channels lowered the linked score from 24,078
to 23,913.

The three channels kept their original masks, shifts and output stores.
The 0x190 frame held, and emitted instructions increased from 11,850 to
11,854. The comparison reported two fewer immediate mismatches and five
fewer reordered or unmatched opcode rows, alongside more register-only
rows. A fresh link reproduced every comparison row.

The repair checks that the affected locals are private within the switch
and that the first red and green come from the same packed input. It
rejects extra uses that would make the substitution change a live value.
