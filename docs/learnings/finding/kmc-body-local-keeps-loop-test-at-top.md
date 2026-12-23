---
title: A local declared in the loop's body keeps GCC 2.7.2 from rotating the loop
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-23
---

A 1709-instruction N64 object updater. Its two search loops test the exit at the top (`slt; beqz out`) and jump back
from the bottom (`bc1t top`). Written `for (;;) { if (G >= N) { break; } ..; dist = ..; if (!(dist > K)) { break; } }` with
`dist` declared at the function's head, ours entered each loop with a `j` to a test at the bottom.

The source change: `f32 dist;` declared as the first line of each loop's body, nothing else. 3005 -> 0 (the exact source
with that edit reverted, judged in the standalone judge).

Why, from stmt.c: `expand_end_loop` moves a leading conditional exit to the loop's end, but its scan stops at
`NOTE_INSN_BLOCK_BEG` ("moving them is not valid"). A body with a declaration starts with that note, so the exit is never
found. A `while (cond) { T x; .. }` has its test before the note and is still rotated.

Other edits of the same function, each reverted alone from the exact source:

- `normalize(v)` and the three stores after it written in both arms rather than after the `if`: 2980 -> 0
  (`block_tail_into_if_arms`). The clue was `swc1; addiu $a0` in one arm and `addiu $a0; swc1` in the other before one
  shared `jal`: tails merged only up to the call.
- A later loop's counter in a local of its own, not the record index's: 2663 -> 0.
- The slot search as a backward `goto`, whose literal stays in the loop: 1645 -> 0 (`loop_goto_form`).
- A spilled `u8` flag set before the call it was set after: 620 -> 0 (decomp-repair `local_flag_set_before_call`).
- `!(a < b)` for `a >= b` on two float globals: 400 -> 0 (`float_names_ge_negated_less`).
- One float local for a distance and, later, a step: 45 -> 0 (`float_local_merge`).
- `a.x = b.x + a.x` for `a.x += b.x`, three sums: 30 -> 0 (`member_sum_added_value_first`).
- Two pointers declared before the flag, for their spill slots: 7 -> 0.

What got there: not the draft (146536, about 30 loose globals) but one typed rewrite with the record type a matched
function of the same file declares, 12053 at the first compile.

Failed experiments: `loop_goto_form` on the rotated loops stops at 2160. The point table read through
`((Path *) &G)[i].points` with `G` a scalar extern hoists the table's address into a saved register (8736 against 4657
with `extern Path G[];`).

One function's evidence; the reason is read from the compiler's source, and the note was not traced in a dump.
