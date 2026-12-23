---
title: A fenced frame word array walked twice is an initialiser list, subscripts and a head test (SN64 cc1 -O2)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 147-instruction N64 text panel drawer: four word parameters stored into a frame array, a first loop measuring each
non-null line, five rectangle draws, then a loop drawing the lines. SN64 cc1 2.8.1,
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64` (the function's own profile). m2c's draft, saved at 120,
had four `reordered` rows: the `lui` of the hoisted string address sat after the cursor set and the stores.

The source change, and the measured result before and after (scores, the judge used):

The app's judge. Three edits, 120 -> 0:

- `s32 a[4] = { arg0, arg1, arg2, arg3 };` in place of four stores inside `do { } while (0)` with the fence gone;
- `a[i]` in both loops in place of a `char *` cursor beside the counter (the `lui` then comes before the loop's own
  pointer, which loop.c makes after moving the invariant);
- the second loop's test at its head, `for (;;) { if (i < n) { ..; continue; } break; }`, in place of the flag
  `v = n > 0; while (1) { if (v != 0) { ..; v = i < n; } else { break; } }` (the flag puts the `slt` before the `lui`).

Measured on the draft: initialiser alone 120, walk alone 180, head test alone 120, initialiser and walk 60, walk and
head test 120, initialiser and head test 120, all three 0.

Failed experiments that would otherwise be repeated:

`while (i < 4 && a[i] != 0)` and `for` forms of the first loop, and the four stores placed before, after or inside
one-statement fences in any order, scored 120 to 1020. `prove_chain.py --families all` stopped at its cap of 400
judged children without one below 120.

What is controlled evidence and what is one function:

One function. decomp-repair `frame_word_array_two_walks_indexed` (a JSON rule) makes all three edits as one child.
