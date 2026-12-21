---
title: A halfword loaded and never used beside a stepped one is `+= 0` (SN GCC 2.7.2)
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:
Three N64 object timers of 29 to 42 instructions. Every sixth tick the target steps one halfword of a pair and then
loads the other one, which nothing uses: `lhu $v0, 0x14($v1)`, `addiu $v0, $v0, 1`, `sh $v0, 0x14($v1)`,
`lw $v1, 0x3C($a1)`, `lhu $v0, 0x16($v1)`. m2c drops the last two instructions.

The source change, and the measured result before and after (scores, the judge used):
All scores are fast_judge with the profile above; the app then recorded all three as matched.

| change to the 29-instruction timer's draft | score |
| --- | --- |
| machine draft | 200 |
| `p->x += 1;` then `obj->p->y += 0;`, the pointer read again from its member | 0 |
| the same with `obj->p->y = obj->p->y;` | 0 |
| `p->y += 0;` through the local that held the pointer | 320 |

The store of an unchanged value goes, its load stays. The source moved a pair by (1, 0).

Failed experiments that would otherwise be repeated:
All 396 children of the repair families of that day's library (`prove_chain.py --families all`) stayed at 200.

What is controlled evidence and what is one function:
Controlled: adding the statement to the untouched draft recovers all three functions. decomp-repair's rule
`halfword_pair_zero_step` now makes it, for the halfword above and the one below. Not looked at: which pass
deletes the store, and other compiler builds.
