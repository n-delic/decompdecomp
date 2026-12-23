---
title: IDO -O2 colours a call result passed to the next call when empty `if`s between the calls read the floats assigned after them; that is the "fourth float" in $f12
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 object updater (180 instructions, the flags above). One arm of an if/else computes two floats `y` and `z` that a
call after the join takes (`mfc1 $a2, $f14; mfc1 $a3, $f16`); the arm ends
`z = -absF(sinF(a + K)) * p->f; t = p->g * dt; p->h = t; y = s + t;`. The saved best (80) differed only in 16
float register rows: ours put `y`/`z` in `$f12`/`$f14` and every ugen temporary after them one slot off (ugen hands out
`$f4 $f6 $f8 $f10 $f18` first-in-first-out). About 1,900 spellings (declaration orders, operand orders, extra named
locals, compare mirrors) stayed at 80; the closest kept a named local for the `p->g` load in `$f12`, which put the load
in the wrong register.

The rule (read with the `ido-7.1-listing` build, `-Wo,-zdbug:5`; `passes.py` prints the same colouring):

- uopt's float registers are tried `$f0 $f2 $f12 $f14 $f16 $f18`. Something coloured `$f12` must overlap `y` and `z`
  and emit nothing of its own. Every instruction of the arm after the last call writes a ugen temporary or `$f2/$f14/$f16`,
  so that something has to be a value whose only instructions are ones the target already has.
- The inner call's result is such a value: `sinF`'s `$f0` moved to `$f12` for `absF`. Normally it lives in one
  block and is ugen's. Written `t = sinF(a + K);` followed by `if (y) {} if (z) {}` before the outer call, the empty
  tests end blocks, so `t` spans blocks and uopt colours it, in `$f12` (the argument it is passed in).
- The tests read `y` and `z` before they are assigned, so uopt starts their live ranges at the tests, overlapping `t`:
  they interfere with it and are coloured `$f14` and `$f16`. ugen emits loads of `y` and `z` from their frame homes for
  the tests, and as1 deletes those dead loads (and its own `mov.s` chain), so the object has no extra instruction.
- One more `if (z) {}` after the if/else, before the call that takes `y` and `z`, gives `y` the colouring order the
  target needs (without it 15).

The source change, and the measured result before and after (scores, the judge used):

```c
temp = sinF(sp5C + 1.57079637f);
if (var_fa1) {} if (var_ft4) {}
var_ft4 = -absF(temp) * p->field_1A4;
temp_fv1 = p->field_19C * arg2;          /* no named local for the load */
p->field_1A0 = temp_fv1;
var_fa1 = sp54 + temp_fv1;
} else { var_ft4 = 0.0f; var_fa1 = arg2; var_fa1 = p->field_19C * var_fa1; }
if (var_ft4) {}
translate(m, 0.0f, var_fa1, var_ft4);
```

with the tail compare `(limit = p->field_44 - maxAt(..)) <= 0.0f` (the difference in `$f2`), and the frame
homes put back (`s32 m[16]`, one float declared after `limit`): **80 -> 0** in the app (fast_judge agreed). Steps:
the split call with both empty reads 68 (frame aside), the frame 25, the join read 10, the else arm 0.

Failed experiments that would otherwise be repeated:

- Either empty read alone: 185 / 190. Without the join read: 15. The else arm without the copy (`var_fa1 = p->field_19C *
  arg2`): 30; the tail with `limit = 0.0f` and `<= limit`: 60.
- Empty reads of `sp54`, `arg2`, `temp_fv1` or the outputs anywhere else in the arm, a dead product or load read by an
  empty `if`, the angle `sp5C + K` in a local, the sin result in a local without the reads, the outputs assigned from the
  sin result first (`z = sinF(..); z = -absF(z) * ..`), the outputs as a reused float parameter: none moved both
  outputs off `$f12`.
- The sin result spanning blocks with an `if (t) {}` on itself after `absF`: `t` lives across the call and is
  stored to the frame (extra `swc1`).

What is controlled evidence and what is one function:

The mechanism is controlled on this function: the listing shows `t` coloured `$f12` and `y`, `z` with `$f12` (and `$f14`)
forbidden by interference exactly when the two reads are there, and the rows follow. The empty `if`s on uninitialised
locals are scaffolding (they change no behaviour); the original source may have had another shape that crosses a block
there. Related: `ido-empty-if-on-float-product-colours-it.md` (an empty `if` makes a product span blocks) and
`ido-empty-if-on-call-result-makes-v0-busy.md`.
