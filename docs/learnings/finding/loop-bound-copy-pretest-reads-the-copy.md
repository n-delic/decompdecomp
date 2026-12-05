---
title: loop bound copy pretest reads the copy
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1
evidence: observation
date: 2026-12-05
families: loop_bound_copy_outlive
---

What the function (or case) looked like and the exact compiler and flags:

An N64 grid walker (SN64 GCC 2.7.2, `-G0 -mips3 -O1 -mgas -meb -mhard-float`, 92 instructions) with three nested `for`
loops and, inside an `if`, `limit = count; for (k = 0; k < limit; k++) T[k].value = *src;` where `count` is a local
loaded once before the outer loop. The target is `move $a2,$t3; blez $t3; ...; slt $v0,$a0,$a2`: the pre-test reads
the source, the bottom test the copy. Every saved spelling gave `blez $a2` (score 5 for over 150 hours of attempts).

Why: cse.c `make_regs_eqv` makes the newer register of a copy the canonical one of its quantity when it lives longer
than the old one (`uid_cuid[regno_last_uid[new]] > uid_cuid[regno_last_uid[firstr]]`) and beyond the block. `limit`'s
last mention (the bottom test) is after `count`'s (the copy), so the pre-test that jump.c duplicated above the loop is
rewritten to `limit`.

The source change, and the measured result before and after (scores, the judge used):

- A later mention of `count` after the loop (`limit = count;` again, or a dead `idx = count;`): `count` stays
  canonical, `blez $t3`, score 5 -> 40. The dead store is deleted before flow, but the pre-test no longer names `limit`,
  so its weighted references fall 13 -> 9 and its priority (`floor_log2(refs) * refs / live`, 9 refs over 14 insns =
  1.93) drops below the inner counter `j` (2.105): `$a2`/`$a3` swap.
- `do { limit = count; for (...) {...} } while (0);` around the copy and loop puts their references a loop level
  deeper: with the later mention, exact (40 -> 0). Without the later mention it is 90 (the copy is canonical again).
- `do { } while (0)` around the copy only (not the loop): 90 (it splits cse's block; the copy becomes canonical).

The match relies on the later mention, which is a dead store (scaffolding). decomp-repair `loop_bound_copy_outlive`
offers the combination (and the later mention alone) as children.

Failed experiments that would otherwise be repeated:

Guard `if (count > 0)` around or before the loop (60-385: an extra `blez` or the frame drops to 0x10); `k < count`
(235); `limit = D_80093274` inside the `if` (520: the load is not hoisted); an inline helper taking `count` (235);
`register`, declaration order and `k = 0` before the copy (all 40).

What is controlled evidence and what is one function:

One function, measured with the app's judge (`fast_judge.py`, then `compile_and_diff` recorded 0). The cse rule is read
from the SN64 2.7.2 source (`cse.c`); the priority numbers are from `passes.py`.
