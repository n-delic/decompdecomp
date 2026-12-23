---
title: addresses and float constants loaded again after a two-way choice: the statements after the call sit in both arms (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

An N64 menu setup of 3,483 instructions that places about twenty models, each through the same run of calls. Its saved
best was m2c's draft, 288798; a rewrite typed from the target (a 0x34-byte model record, the save record a matched
caller already declared, a `switch` per mode) judged 21375 at the first compile.

What gave the shape away: one model chooses its asset name by a field (`bne $v1, $v0; lui/addiu $a0; lui/addiu $a0`),
which looks like `f(c ? A : B, ..)`. The calls after it still use the block's saved registers, but three calls later the
target loads the record's address and every float constant again (`lui $s0; addiu $s0; lh $a0, 0($s0)`), in the middle of
what reads as straight-line code. cse forgets what it knows at a label, so a label stood there: the join of an `if`/`else`
whose arms each hold the call and the statements after it. GCC cross-jumps the equal tails, which leaves only the argument.

Steps, each judged by the app's judge in isolation, the last confirmed in the app:

| edit | score |
| :-- | --: |
| typed rewrite from the target | 21375 |
| the asset index in its own local, inner loops on the other counter | 20935 |
| four-byte label copies as `strcpy` of a literal, not a struct assignment | 18715 |
| the `?:` call and the three statements after it in both arms | 10940 |
| a loop's constant argument as a local (`lui $s3, 0x82; sra`), one position set before its matrix copy | 9800 |
| the byte global whose load the delay-slot scan never crosses declared `volatile` | 0 |

The last step is docs/learnings/finding/reorg-volatile-load-stops-forward-call-slot-fill.md, met again: only delay slots
differed, and the final scheduling dump already had the target's order.

Failed: the pool call written as an argument of the spawn call (10940 -> 15835); the position stores after the matrix copy
everywhere (35390).

decomp-repair #5082: the new rule `ternary_call_tail_into_arms` (18715 -> 10940 in one child) and
`branch_slot_load_extern_volatile`, which now accepts an address load before the volatile one (9800 -> 0 in one child).
One function; the cse reset at the join is the same mechanism in any block, but has not been tested apart from it.
