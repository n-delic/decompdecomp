---
title: a grid loop's bound `w + 1` computed once before the loops comes from scalar size locals, not a size struct
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 300-byte N64 grid walker, SN GCC 2.7.2 build 0006 `-G0 -mips3 -mgp32 -mfp32 -O2`: two getters write the grid's width
and height through out-pointers into the frame, then two nested loops visit `h` rows of `w + 1` cells. The target
computes `addiu $s3, $v0, 1` once before the outer loop and compares the inner counter with `$s3`; m2c's draft stored
both sizes into a `Vec2 size` local and rebuilt `size.x + 1` every row (an `lw` from the frame and an `addiu` inside
the outer loop).

The source change, and the measured result before and after (scores, the judge used):

```c
Vec2 size; gw(g, &size.x); gh(g, &size.y);           /* before */
for (i = 0; i < size.y; i++) { cnt = size.x + 1; for (j = 0; j < cnt; j++) ... row++; }

s32 w, h; gw(g, &w); gh(arg0->grid, &h);              /* after */
for (i = 0; i < h; row++) { for (j = 0; j < w + 1; j++) ...; i++; }
```

`fast_judge.py` under the profile above: 295 -> 0 with all of these together (accepted by the app with a per-function
profile); the scalar locals were the step that moved the bound out of the loop, the others fixed the order of the
row/counter steps and one register (`u16` for a byte accumulator, the second getter reading `arg0->grid` again).

The likely reason (not isolated by a controlled test): loop.c only hoists an invariant whose operands it can prove unchanged in the loop. A field of an
address-taken local struct is a memory reference that the stores in the loop body (through a struct pointer) may
alias under 2.7's in-struct rule, so `size.x + 1` stays in the loop; two separate address-taken scalars are not
in-struct, cannot alias the struct stores, and `w + 1` is hoisted into a saved register. When the target computes a
bound once before its loops, write the sizes as separate scalar locals.
