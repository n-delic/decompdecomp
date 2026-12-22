---
title: In a unit of matched predecessors, a volatile global in one file changes the size of another
kind: finding
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 501-instruction N64 graphics-thread loop at 28 mod 32, exact but for one nop before its dead epilogue (100). Once its
last open predecessor matched, the seven matched functions back to the file's 32-aligned start could go in front
(ido-infinite-loop-epilogue-alignment.md), but the unit judged 200, not 0.

The source change, and the measured result before and after (scores, the app's judge):

Compare each function's size in the unit's object with its real size: one predecessor was 196 bytes instead of 204.
Its matched C declared a global `volatile s32` that two other files declare `s32`; `predecessor_units.unit` declares it
once and casts the reads, `((volatile s32) G)`, and a cast value is not a volatile access. Written without `volatile`, its last
`if (G != 0) { .. }` as the guard `if (G == 0) { return; } ..`, that predecessor is exact by itself and in the unit: 200 -> 0.

The next function of the file (104 instructions, 16 mod 32) is exact with the same start, which makes nine functions;
`predecessor_context.MAX_FUNCTIONS` is eight. In the isolated judge it goes from 400 to 0; the app has not judged it.

Failed experiments that would otherwise be repeated:

- `volatile` for the whole unit: the other file's function grows by 8 bytes (200).
- `(*(volatile s32 *)&G)` at the reads: 4 bytes too many (100), IDO builds the address in a register.

What is controlled evidence and what is one function:

One unit. That a `volatile` in a matched IDO -O1 source can stand for a guard return's reload was seen before on a
parameter (ido-o1-guard-returns-reload-parameter.md).
