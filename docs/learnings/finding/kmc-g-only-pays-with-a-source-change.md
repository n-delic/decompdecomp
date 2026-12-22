---
title: KMC -g that only pays together with a source change
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

N64 functions exact only with `-g` added AND a source change. Scores are the app's judge, saved C under `-O2`, and the
pair `app/debug_pairs.py` finds (all 0):

- a 6-instruction zeroing function, saved 60: fence `do { } while (0)` opened (100 alone, 60 fenced with `-g`);
- a 29-instruction float leaf, saved 100: body on one line with one break before a later store (200 as written under `-g`);
- a 205-instruction sound updater, saved 120: unreturned value type written `void` (160 alone, 100 `-g` alone);
- a 40-instruction vector normalise, saved 160: load temporaries inlined (200 `-g` alone);
- a 22-instruction cross product, saved 100: statements joined on one line but the last.

Marks of `-g` in the target: a `nop` before a `mul.s` that follows no multiply, or `addiu $sp; jr $ra; nop`.
A delay slot left empty after a `bnez` has no such mark; there the neighbouring functions' `-g` profiles are the signal.

Do not drop `-g` because the unchanged C scores worse with it. Each case is one function, not a controlled compiler test.
