---
title: Three byte flags tested at joins, a signed remainder of a u32 random call and two lone bytes: a player-select step from a plain rewrite (4160 -> 0)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 411-instruction N64 player-select step, already under the right profile, with a saved best of 4160 after 71 attempts and
several frame and register searches. A plain rewrite from the target and the matched neighbours' types judged 1415 at once and 0
after three edits (two globals for a record, the arms of one `if` swapped, two updates in the other order).

The source change, and the measured result before and after (scores, the judge used):

Isolated judge, version 2 scores. Cumulative, from the saved best; "alone missing" is the exact C with only that edit undone:

| edit | cumulative | alone missing |
| --- | --- | --- |
| `v = flag & 0xFF;` on every path into `if (v != 0 ...)` becomes `u8 flag` tested directly, three flags | 3665 | 410 |
| the pad table indexed by the player index again (a rewrite had dropped it) | 2275 | 1390 |
| m2c's sign-bias block of a random result is `% 8` | 2305 | 1035 |
| a record's two bytes are two globals | 1240 | 1530 |
| a lost `else` arm, and a stored byte reread instead of recomputed | 775 | 165 and 300 |
| tables as typed arrays indexed by the global, `T[gIndex]` and `U[T[gIndex]]` | 245 | 330 |
| `rec.flags &= ~4;` and `rec.flags \|= 4;` without a temporary | 0 | 245 |

- A target `andi $v0, $s3, 0xff` in the delay slot of every branch to one test is the byte local's extension, which reorg
  copies into each slot; m2c spells the copies as assignments. The flags are `u8` and the test is `if (flag && ...)`. A
  zero-initialised chain `s4 = 0; s3 = s4; s2 = s3` in the prologue is only cse on three `= 0`.
- The random routine's matched prototype returns `u32`, so `f() % 100` gives `multu`; a target `mult $v0` after the call (and
  `bltzl; sra; sll; subu` for a power of two) is `(s32) f() % K`: 880 -> 80 for the constant, -> 0 with the power of two.
- `lui $v1, %hi(X + 1)` at every access of the second byte, and never an `addiu` of X, means two globals. As a record the
  compiler keeps X's address in a saved register (1065).

decomp-repair rules `masked_flag_join_test` (410 -> 165, 4160 -> 3695) and `signed_call_remainder` (880 -> 0) make the first
and third edits. `assignment_at_use` makes the last one.

Failed experiments that would otherwise be repeated:

Every child of the library's families was judged on the exact C with one edit undone: byte flags 410 -> 335 at best, remainder
1035 -> 1020, record 1530 -> 1470, all by unrelated reordering. Three of the edits undo damage from earlier steps, two of them
changes a search kept because the wrong program scored better, so 40 attempts tuned registers around a missing instruction:
when a row the target has is simply absent from ours, compare the best with the machine draft before any allocation work.

What is controlled evidence and what is one function:

The table is controlled (one edit at a time), from one function. That reorg makes the delay-slot copies is a hypothesis; the
dumps were not read.
