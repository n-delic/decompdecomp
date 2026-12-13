---
title: bit writer predecrement and mask fold
kind: function
compiler: SN64 GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A 35-instruction N64 bit writer (`{u8 *ptr; s32 count;}` stream, value, bit count), SN64 GCC 2.8.1 with the flags
above. The loop is not rotated (`bltz` at the top, `j` back with the counter's decrement in its slot), the constants 7
and 1 hoisted into `$t1`/`$t0`. The saved best stayed at 35 for three agents: seven register rows, the shifted value,
the decremented cursor and the masked bit in `$v1`, `$v0`, `$v1` where the target has `$v0`, `$v1`, `$a0`.

The source change, and the measured result before and after (scores, the judge used):

Two edits, judged with the app's judge-worker (`fast_judge.py`) and confirmed by `compile_and_diff`:
- the cursor decrement m2c staged through a temporary (here even a pointer round trip,
  `a = (void *) F; t = (u32) a - 1; F = t; if (t < 0)`) written `if (--F < 0)`;
- the bit masked in a second statement (`bit = value >> n; bit &= 1;`) written `bit = (value >> n) & 1;`.

Alone: decrement folded 35 (unchanged), mask merged 500. Together: 0. A `{u8 *ptr; s32 count;}` struct in place of the
offset casts gives the same scores. The loop must stay `for (;;) { if (n >= 0) { ...; n--; continue; } break; }` (or
`while (1) { if (n < 0) break; ... }`): a `for`/`while (--n >= 0)` rotates (720) and a goto loop loses the hoisted
constants (1150). decomp-repair `predecrement_test_fold` emits both edits as one child.

Failed experiments that would otherwise be repeated:

From the notes of earlier agents: u8/u16/s16/u32 flag types (105-615), explicit boolean, register hints, distinct cursor
local, other SN 2.7.2 profiles (35/105), -O1 (905), no first or second scheduler. `prove_chain.py --families all
--combine 8` on the saved best: no child of 366 improved on 35.

What is controlled evidence and what is one function:

One function. Hypothesis (not checked in the pass dumps): the temporary and the two-statement mask each add a
block-local quantity that local-alloc ranks ahead of the shifted value.
