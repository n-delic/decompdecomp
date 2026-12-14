---
title: rotated cursor peel gives an extra move
kind: finding
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 13-instruction record reset in an N64 game (SN GCC 2.8.1, flags above): three loop iterations clearing two
bytes at `p = arg0 + i`. The target computes `addu $v0, $a0, $v1` before `addiu $v1, $v1, 1` at the top of every
iteration (reorg copies it into the backedge's delay slot); m2c's draft peeled the first cursor (`p = arg0;` before
the `do`) and refreshed it after the step (`p = arg0 + i;` as the body's last statement). The peel is a second set,
so the cursor got its own register: an extra `move $a1, $a0` and three register rows (215).

The source change, and the measured result before and after (scores, the judge used):

`p = arg0; do { i++; p[0xF] = 0; p[6] = 0; p = arg0 + i; } while (i < 3);` written as
`do { p = arg0 + i; i++; p[0xF] = 0; p[6] = 0; } while (i < 3);` (the counter is 0 at entry). 215 -> 0 in
fast_judge and the app, alone, with the saved best's `do { } while (0)` fences untouched. decomp-repair family
`rotated_cursor_top_set` emits it; its child from the saved best judged 0.

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` (400 of 508 children judged) found nothing; `rotated_cursor_inline` declines the shape
because the cursor's reads come after the counter's step.

What is controlled evidence and what is one function:

One function; the equivalence conditions (counter 0 at entry, test only reads it, no `continue`, cursor dead after
the loop) are checked by the family.
