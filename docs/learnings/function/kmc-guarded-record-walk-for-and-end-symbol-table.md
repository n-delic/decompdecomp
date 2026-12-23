---
title: kmc guarded record walk for and end symbol table
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 460-instruction N64 palette-animation walker (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`): a table of 0x14-byte
records (a name word, then `s16 lo, hi; s8 step, kind, delay; s16 timer; u16 *data`) walked to a zero name, a timer per
record, and a 14-entry jump-table `switch` on `kind`: two palette rotations, two swap loops, two 15-halfword copies
from constant tables, three constant-store cases and four wrap-around steps that call a 5-argument tile-size patcher.
The target keeps the record pointer in `$s3` and a second pointer `$s0 = $s3 + 4` (a giv of the walk), and the
patcher's fifth argument `-1` in `$s4` across the loop.

The source change, and the measured result before and after (scores, the judge used):

m2c's draft was 15714 (app judge). A typed rewrite from the target, one record type and the sibling's
`if (p != NULL && p->name != 0) do { .. } while` walk, was 4535 at the first compile. Then, each measured with the
app's judge run standalone (`fast_judge.py`) and the last confirmed by `compile_and_diff`:

| edit | score |
| :-- | --: |
| typed rewrite (record, `switch`, `for` loops) | 15714 -> 4535 |
| the constant tables as arrays at their start, `extern u16 D_800BF450[];` read `[14]` .. `[0]`, not `(&D_800BF46C)[0]` .. `[-14]` | 2875 |
| case bodies in the target's block order (10, 11, 13, 12: m2c had it right, the rewrite had not) | 480 |
| rotations: `i = p->hi; t = a[i]; for (i--; i >= p->lo; i--)` (not `t = a[p->hi]; for (i = p->hi - 1; ..)`) | 400 alone |
| swap counts: `i = p->lo; n = p->hi - i + ..; for (; i <= p->hi; i++)` | 410 alone, 330 with the rotations |
| the walk as `if (p != NULL) { for (; p->name != 0; p++) { .. } }` | 30 |
| `n = p->hi - i + 1 + p->step;`, not `p->hi - i + (p->step + 1)` | 0 |

- The target reads the tables at `0($s2)`, `-0x2($s2)` .. `-0x1C($s2)` off a hoisted `la $s2, D_800BF46C`: the END of the
  table. That is cse's doing: the first element written (`[14]`) makes `T + 28` a register and the rest become negative
  offsets from it. Writing the reads off the end symbol gives `lhu %lo(D_800BF46C)` for `[0]` and a hoist of
  `D_800BF46A` instead.
- With the guarded `do { ..; p++; } while (p->name != 0);` the switch's out-of-range branch is a `beqz` to the step;
  as a `for` with the step in its header, reorg predicts it taken and writes the target's `beql ..; addiu $s3, $s3, 0x14`
  (jump.c's copied exit test puts a loop-test note after the step's label). The same holds for the `bgtzl` of the timer test.
- `(step + 1)` in parentheses comes out as `((hi - lo) + 1) + step`; `hi - lo + 1 + step` gives the target's
  `(hi - lo) + (step + 1)` (`subu $a0; addiu $v1, $v1, 1; addu $t1, $a0, $v1`).

decomp-repair #4828 adds these as rules: `guarded_walk_do_while_for` (a second site, the `NULL`-guarded walk),
`loop_counter_set_before_lead_read` (both counter edits as one child), `difference_plus_incremented_term`. The table step
is on the repair list (`end_symbol_table_start_array`): a rule can't compute the start address.

Failed experiments that would otherwise be repeated:

- A local pointer for the table (`src = &D_800BF46C; src[0], src[-1], ..`): 12638.
- `while (p->name != 0) { ..; p++; }` and `do { .. } while ((++p)->name != 0);`: 330 each, no change from the guarded
  do-while.
- Other spellings of the count: `p->step + 1 + (p->hi - i)` 20, `n = p->hi - i; n += p->step + 1;` 370,
  `p->step + (p->hi - i) + 1` 800.
- `reassociate`, `guarded_loop_for`, `guarded_do_to_for`, `guarded_exit_for_loop`, `guard_over_for`,
  `reorder_shared_label_cases` and `negative_offset_base` (prove_chain) made no child that improved on these states.

What is controlled evidence and what is one function:

One function; every score is the app's judge (standalone and `compile_and_diff`), and the exact source is recorded as
matched. The reorg and fold-const explanations are hypotheses read from the scores and the rows, not from the compiler
source.
