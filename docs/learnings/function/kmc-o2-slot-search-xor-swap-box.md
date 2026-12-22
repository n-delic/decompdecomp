---
title: KMC -O2 free-slot search, XOR coordinate swaps and chained colour bytes (2975 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 162-instruction N64 box builder (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile, unchanged).
It searches a 4-entry table of 0x20-byte slot records for one whose `active` byte is 0, swaps the corners with three
`xor` rows each when they are out of order, writes two colours' bytes, spawns five actors with the box's position and
size, trims four of them into edges and refreshes each. m2c's draft was the saved best at 2975: a `goto` search loop over
an `M2C_UNK *` stepped by 8, the swaps through a temporary (`t = a ^ b; b ^= t; a = t ^ b;`), and `M2C_FIELD` runs.

The source change, and the measured result before and after (scores, the judge used):

- Plain C written from the target with the slot record a matched neighbour already declares for the same symbol
  (`Slot`, `extern Slot D_80078634[4]`) and a local actor record: `for (i = 0; ...; i++, s++) { if (s->active == 0) break; }
  if (i < 4) { ... }`, `a ^= b; b ^= a; a ^= b;`, `s->actors[i]->x = x0;`, `s->actors[2]->y++;`: 310 (`fast_judge.py`).
- The colours' chained stores (`s->r1 = s->g1 = s->b1 = 0x8C;`) one statement per member in written order: 270. GCC
  stores a chain from its far end, so the target's `sb 4, 5, 6` order is three statements
  (`multi_chained_assignment_split` finds it).
- The search's cursor start written in the `for` header after the counter's, `for (i = 0, s = D_80078634; ...)` (or
  `i = 0; for (s = D_80078634; ...)`): 0. Pseudos are numbered in written order, and the counter set first takes `$s2` and
  its prologue slot first (decomp-repair `stepped_start_into_for_header`).
- From the exact source, m2c's temporary swap put back costs 170: the temporary gets a third register. decomp-repair
  rule `xor_swap_temp_inline` (#4370) writes the swap in place.

Failed experiments that would otherwise be repeated:

None needed; the search-only rewrite of m2c's draft (cursor kept as `M2C_UNK *`) is 2775, so the typed records and the
swap carry most of the first step.

What is controlled evidence and what is one function:

One function. The three edits were each measured alone on the plain source; the step from m2c's draft to the plain
source is on the repair list (1797947223-52de).
