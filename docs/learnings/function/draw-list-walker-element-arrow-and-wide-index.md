---
title: draw list walker element arrow and wide index
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

Two twin loops in an N64 racing game (SN GCC 2.7.2 `-G0 -mips3 -O1`, 86 and 77 instructions) walk an 8-byte draw-list
record array with a `u8` index and a `u8` count of non-`0xFE` entries, look up a 0x24-byte row by the entry's `s16`
row number, read the row's style byte at 0x15 and index a 6-byte style table with it, then call a per-entry builder
with the index. The target hoists `&polyVertRows` (and `&drawListEntries`) into saved registers and loads
`lbu 0x15(row)`.

The source change, and the measured result before and after (scores, the judge used):

- Row read: `polyVertRows[e->row].style` folds 0x15 into the symbol (`lui; addu; lbu %lo(polyVertRows+0x15)`), base
  not hoisted, one saved register short: 758. `r = &polyVertRows[e->row]; r->style` (or `(polyVertRows + e->row)->style`)
  is exact (0). `prove_chain --families all` from the 758 source stalled at 295; decomp-repair family
  `global_element_arrow_member` (#2811) now offers the `(G + i)->member` child, which judged 0.
- Wide index: the second twin passes the index to the callee, and the target reuses the loop top's `andi a0, i, 0xff`
  for the call. `s32 k = i;` at the loop top, used for `drawListEntries[k]` and `func(k)` with the callee declared
  `(s32)`, took 250 -> 10 (with the `u8` prototype it was 230: the callee's `u8` conversion re-adds `andi`).
- The last 10 was a misread condition: the target calls when `hi <= depth < lo` (both branches skip to one label).
- Judged with the app's judge-worker (`fast_judge.py`) and confirmed matched in the app.

Failed experiments that would otherwise be repeated:

- Declaration order of `i`/`n` swaps `$s1`/`$s2` (10 points); keep the counter that the loop test reads second.
- `prove_chain` reached 35 on the second twin only by dropping the call argument (`target_call_arity`), which is not
  faithful: the callee starts with `andi $a0, $a0, 0xff`.

What is controlled evidence and what is one function:

One pair of twin functions; the arrow-member rewrite is one family proven on one function.
