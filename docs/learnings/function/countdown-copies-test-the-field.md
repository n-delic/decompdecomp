---
title: A countdown held in locals: the target compares the compiler's own copy of the loaded timer
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags:

A 20-instruction leaf of a GBA game that counts down a halfword timer in a record, and when it is already zero clears
three words and a flag bit. The saved best (score 5) held the timer in a chain of locals and had every instruction but
one: the target compares its copy of the loaded value (`ldrh r1; adds r2, r1, #0; cmp r2, #0; subs r0, r1, #1`), ours
compared the load itself (`cmp r1, #0`).

The source change, and the measured result before and after (scores, the judge used):

`key = F; do { temp = key; t = temp; if (t != 0) { F = (u16)(t - 1); return; } x68 = ... = t; ...` written as
`if (F != 0) { F--; return; } x68 = ... = 0; ...`: 5 -> 0 (the app's judge, byte-identical). `F -= 1` and `--F` give
the same bytes. The compiler makes the copy itself and reuses that register as the known zero in the stores.
The one edit on the saved best is decomp-repair `staged_countdown_in_place`. Where the test sits matters too: written
inside the `do { } while (0)` the copy chain had opened it scores 150, moved above it 0 (the family offers both).

A clean rewrite (a record with `u16 timer` and a one-bit `u8` flag) scores 20 with the stores written
`a = b = c = 0` in field order (chained stores are emitted right to left) and 0 once the chain is reversed.

Failed experiments that would otherwise be repeated:

- The whole repair library from the saved best before this family (`prove_chain.py --families all`, 334 children):
  nothing improved on 5. The app had recorded 2748 reuse and repair trials.
- On the machine draft: the field test alone is 250 while the flag clear stays `(u8)(-2 & F)` (`movs r0, #0xfe` for
  the target's `movs r0, #2; negs r0, r0`); `F &= -2` and `F &= ~1` are 250 too, a one-bit member clear is 0. The test
  and step through a `u16` or `s32` temporary stay at 750 (500 with the bit member).
- The library already reached 0 from the machine draft in two steps (`narrow_widening` 750 -> 250,
  `constant_operand_local` 250 -> 0); the search was working from the saved best, which had no such path.

What is controlled evidence and what is one function:

The variants above are controlled, on one function under old_agbcc. On the same game's 699 open functions with a
saved source the family fires on 3; its children left each score as it was (20, 575, 720), judged on the saved
sources.
