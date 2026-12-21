---
title: A float local reused in a later block keeps each difference out of local-alloc's tie chain
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 274-instruction vertex lighting pass in an N64 game (SN GCC 2.7.2 0006 `-O2`, applied through an exact
`compiler_experiments` trial). Its inner loop sums three squared differences between a vertex's `s16` position and
a light position held in three stack floats, `d = (x - px)^2 + (y - py)^2 + (z - pz)^2`, then, in the `if (d <= r)`
arm, forms three products `pr = d * fr; pg = d * fg; pb = d * fb` that `trunc.w.s` consumes. Target rows:

```
lh   $v0, 0($t0);  lwc1 $f0, 0x60($sp); mtc1 $v0, $f2; cvt.s.w $f2, $f2; sub.s $f2, $f2, $f0; mul.s $f2, $f2, $f2
lh   $v0,-0xc($a1); lwc1 $f0, 0x64($sp); mtc1 $v0, $f4; cvt.s.w $f4, $f4; sub.s $f4, $f4, $f0; mul.s $f4, $f4, $f4
lh   $v0,-0xa($a1); lwc1 $f0, 0x68($sp); mtc1 $v0, $f6; cvt.s.w $f6, $f6; sub.s $f6, $f6, $f0; mul.s $f0, $f6, $f6
add.s $f2, $f2, $f4;  add.s $f0, $f2, $f0
... mul.s $f2, $f0, $f12;  mul.s $f4, $f0, $f10;  mul.s $f6, $f0, $f8     (the products)
```

The tells: every position load is `$f0`, the z square is *not* in the z difference's register (`mul.s $f0, $f6, $f6`),
and the three differences sit in exactly the registers the three products take later (`$f2/$f4/$f6`).

The rule: local-alloc (`combine_regs`) ties a block-local float temporary to the next one when it dies there, so
`cvt -> sub -> mul` becomes one quantity. With fresh temporaries the z chain (shortest, highest priority) takes `$f0`
first, pushing `pz` to `$f6` and swapping x/y (`$f4/$f2`). A difference stored into a local that is also referenced in
another basic block (here the product locals the arm assigns later) is not block-local: local-alloc cannot tie it,
global-alloc places it by preference (the first operand of the `minus`), and the square becomes a separate local
quantity that takes `$f0`. Writing the conversion into the local first (`L = x; L -= px;`) puts the `cvt.s.w` in the
same register too.

The source change, and the measured result before and after (scores, the judge used):

```c
-            d = (v->ob[0] - px) * (v->ob[0] - px) + (v->ob[1] - py) * (v->ob[1] - py) + (v->ob[2] - pz) * (v->ob[2] - pz);
+            pr = v->ob[0];
+            pr -= px;
+            pg = v->ob[1];
+            pg -= py;
+            pb = v->ob[2];
+            pb -= pz;
+            d = pr * pr + pg * pg + pb * pb;
             if (d <= intensity) {
                 pr = d * fr;  pg = d * fg;  pb = d * fb;   /* unchanged: the later block that reuses them */
```

fast_judge under that profile: 115 -> 0; the app recorded the match through the exact trial. The three conversions
first and then the three `-=` is also 0.

Failed experiments that would otherwise be repeated:

- Fresh `f32 dx, dy, dz` (as differences, as squares, `dx *= dx`, `d += ...` accumulation, conversions staged into
  them): 100-115, all with the tied chains.
- The same reused locals with the subtraction in one statement (`pr = v->ob[0] - px;`): 160 (the `cvt.s.w` lands in
  another register).
- Every order and association of the three terms: 75-152; `pz - ob` operand order: 50 but a different program.
- `-fno-schedule-insns`, `-fno-caller-saves`, `-fforce-mem`, other `-f` toggles: no help.

Other steps of the same match (each its own repair request): `f32 pos[3]` passed by address split into three scalars
(1390 -> 175: the store of an accumulated element then moves into the next `jal cosf`'s delay slot); a running byte
maximum written `t = X; if (t < c) t = c; X = t;` with a `u8 t` (store always, `move` in a `bnel` slot; 3085 -> 1390).

What is controlled evidence and what is one function:

One function, verified exact. The mechanism (cross-block reference -> no local tie) was checked by the dumps: with
fresh temporaries `.lreg` shows the float, difference and square of each axis in one register; with the reused
locals the differences are allocated by global-alloc. Try it when a float chain's registers are rotated and a later
block assigns locals of the same type that are dead at the site.
