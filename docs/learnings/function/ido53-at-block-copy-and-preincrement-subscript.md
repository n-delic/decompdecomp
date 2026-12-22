---
title: $at record copies name IDO 5.3, and a pre-increment subscript costs a saved register
kind: function
compiler: IDO 5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-22
---

A 221-instruction N64 stream-player loop (IDO 5.3 `-g3 -O1 -mips1 -G 0`): two 24-byte records copied from data into the
frame, globals set, then a loop that steps a table index when a call returns 1 and stops on a pad button.

- The two record copies go through `$at` (`lw $at, 0($t7); lw $t9, 4($t7); sw $at, 0($t6)`): IDO 5.3's block copy. Under
  IDO 7.1 the same C copies through `$t` registers in another order, and no spelling changes that: 3450 under 7.1, 235 under
  5.3 with the same source. A `$at` record copy is a reason to try ido-5.3 before editing C (the brief did not say so here;
  the compiler map did for other functions of the game).
- `sp38 = D[++sp40];` keeps the pre-increment in `$s0` (a saved register and 8 more bytes of frame); `D[sp40 += 1]` computes
  it in a temporary as the target does: 4208 -> 3450 under 7.1, and with everything else in place 623 -> 0 under 5.3.
  decomp-repair rule `ido_preincrement_subscript_compound` (#4357).
- Last 235: `sp4C = 1;` written before the two parameter stores (`D_E128 = arg0; D_E12C = arg1; sStreamActive = 1;`), found
  by scoring the 120 orders of five statements (as1 schedules even under `-g3`): 235 -> 0. `statement_group_order` /
  `paired_statement_moves` are the library's families for this.

App's judge (fast_judge), one function.
