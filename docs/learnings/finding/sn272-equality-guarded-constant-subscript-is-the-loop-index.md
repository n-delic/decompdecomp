---
title: Saved registers holding an element's address inside if (i == K) mean the arm subscripts with i, not K
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 602-instruction N64 menu/startup routine (func_800CA024), SN GCC 2.7.2 `sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb
-mhard-float` (per-function profile; it was saved under 0004). A 43-iteration loop loads a record pair into a global
table, and for one index it loads the second word as well:

```c
for (i = 0; i < 43; i++) {
    tbl[i].a = load(entries.e[i].a, entries.e[i].b, 0);
    if (i == 18) {
        tbl[i].b = load(entries.e[i].a, entries.e[i].b, 0);   /* not [18] */
    } else {
        tbl[i].b = 0;
    }
}
```

The target hoists `&entries.e[18]` (`addiu $s4,$sp,0xA0`), `&tbl[18]` (`addiu $s6,$s3,0x90`) and the 18 for the
compare (`addiu $s7,$zero,0x12`) into saved registers before the loop, reads `4($s4)` and stores `4($s6)`; the frame
is 0x1A0 with `$s6`/`$s7` saved.

The source change, and the measured result before and after (scores, the judge used):

Written with literal `[18]`, GCC folds the addresses into `0xA4($sp)` and `0x94($s3)`, saves two fewer registers and
the frame is 0x198: 4374 in `fast_judge.py` under 0006. Written with `[i]` inside the `i == 18` arm, CSE substitutes
18 from the branch's equality (so it is the same element), but only after loop.c has hoisted the per-iteration
address computations as invariants: frame, prologue and the loop exact, 3245. The function matched after other
edits (statement order, full else-arms); the app records 0.

Failed experiments that would otherwise be repeated:

None tried on this shape; the literal form is what m2c drafts show, so a draft's constant subscripts in such an arm
are worth rewriting first when the frame is 8 bytes short and `$s6`/`$s7` are missing.

What is controlled evidence and what is one function:

One function, judged with the app's judge (`fast_judge.py`, then `compiler_experiments` exact and applied). Repair
request 1797892319-151d asks for the rewrite as a permuter step.
