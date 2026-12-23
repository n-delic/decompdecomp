---
title: a float to u32 switch arm whose jump table needs a written case 0 (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 43-instruction dispatcher on a mode word: one arm passes a float argument to an `s32` callee, four arms call
another function. The target bounds the jump table with `sltiu 6` and its entry for 0 goes to the end.

The source that matched (app's judge):

- the saved best (an m2c draft, 1200 under the project profile) spelled the 2^31 compare and subtract by hand:
  `func((u32) arg0)` is the whole conversion;
- `case 0: break;` is written. Without it the table starts at 1 (`addiu -1; sltiu 5`, 260);
- cases 2 to 5 each have their own call and `break`. Grouped labels on one call give a compare tree, not a table
  (1100 to 1300);
- under `-g`. The same draft under `-g` alone scored 990.

From the saved best under `-g`, `prove_chain.py --families all` reaches 0 in two steps:
`float_unsigned_bound_conversion` (260), then `switch_table_density` (0). No new repair was needed; running library
rewrites under `-g` is what was missing.
