---
title: a 1-bit toggle written through staged byte temps (old_agbcc, 620 -> 0)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 60-instruction Thumb leaf of a GBA game, `old_agbcc -mthumb-interwork -O2`: animation fields set, then bit 3 of
a flag byte flipped. The target tests it with `lsls r0, r2, #0x1c; cmp r0, #0; bge` and writes
`movs r0, #9; rsbs r0, r0, #0; ands r0, r2; strb r0` (or `movs r0, #8; orrs r0, r2`).

The source change, and the measured result before and after (scores, the judge used):

The app's judge and `fast_judge.py`. A `u8` bit-field test gives `ands`; a signed one too; the shift test on the raw
byte with bit-field writes scored 15 (`ands r2, r0`, result in the loaded byte's register). Exact:
`u8 *q; s32 v = *q; s32 r; if ((v << 0x1C) < 0) { r = -9; r &= v; } else { r = 8; r |= v; } *q = r;`.
The state field was also set through a `static inline` setter taking the value (the constant loads before the address).

Failed experiments that would otherwise be repeated:

`obj->b28 &= ~8` / `|= 8` reuses the earlier `0xF7` constant's register; `prove_chain.py --families all` found no
child of 244 from the 15-point source. Queued as repair request 1798027812-b429.

What is controlled evidence and what is one function: one function, accepted by the app's judge.
