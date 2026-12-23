---
title: old_agbcc if/else-if chain over a call result: the first tests read the result, the last a copy of it
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 110-instruction GBA object AI picks an animation from a random roll: `roll < 0x28`, `else if roll < 0x5A`,
`else if roll < 0x96 && (flags & 1)`, each arm setting an animation through an inline setter and calling a handler
stored in the object. The target has `adds r1, r0, #0` right after the call, compares `r0` in the first two tests
and `r1` in the third.

The source change: `roll = f(); r = roll; if (roll < 0x28) .. else if (roll < 0x5A) .. else if (r < 0x96 && ..)`.
Judge score 1580 -> 0 (app judge). With one variable for all three tests, `u32` with casts, or `<= 0x95` in the
last test, it stays at 1580.

One function. decomp-repair rule `chain_call_result_compare_copy` writes it.
