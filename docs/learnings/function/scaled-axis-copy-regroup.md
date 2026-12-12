---
title: scaled axis copy regroup and one extra sum reference
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2
evidence: controlled
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 486-instruction object update, SN64 GCC 2.7.2 build 0001, `-G0 -mips3 -O2 -mgas -meb -mhard-float`. One block reads
x, y and z (`s16`) from a table row picked by a byte field, scales each by one shared factor
(`(a >> 5) * scale`), adds the axis back and stores the three sums. The near-match had the z product in the same local
as the table index, a split copy local carrying z (`zCopy = z;`), the x/y copies written before the products and
`sum = zCopy + sum`.

The source change, and the measured result before and after (scores, the judge used):

40 -> 25 (fast_judge, the app's judge; the app recorded 25). All four steps were needed together:

1. fold the split copy local back into the scale variable (`scale = z;`, `sum = scale - -sum;`), since the scale is
   dead after the products;
2. write the z sum as `copy - -product` like x and y (the copy as the addu's first operand);
3. give the product its own local instead of reusing the table index local;
4. write the three copies after the last product.

An ablation from the 40 source with each step on or off: all four together scored 25, steps 1, 3 and 4 without 2
scored 30, every other combination 40 to 70. One step at a time the beam never got there, so it is now one decomp-repair
family, `scaled_axis_copy_regroup`, which emits the four together in each order of the copies (any order after the
products scored the same 25 in 550 orders tried).

25 -> 0 (the app recorded the match): the last 25 were the flags halfword load (`lhu`, `andi 0x40`, the branch)
in `$v0` where the original has `$a0`. local-alloc gives it the lowest register free over its whole life, so it lands
in `$a0` only when (a) sched1 puts the y copy before the load and the z copy after it, and (b) the z product's quantity
outranks the y table value's. Two edits together:

1. fuse the staged sums into the stores (`obj->sx = vx - -sx;` instead of `sx = vx - -sx; ... obj->sx = sx;`) and
   write the copies in the stores' order (`vx = x; vy = y; vz = z;`). The fused sum is set once, so sched1 gives it
   top priority as soon as its store is placed; each sum lands just before its store, the stores spread out, and the
   flags load (held back three cycles before the earliest store by the memory unit) falls between the y and z copies.
   This alone scores 60: the y table value (5 references over 18 half-insns, 10/18) now outranks the z product
   (6 over 22, 12/22), so the two swap `$v1` and `$a0`.
2. write the z sum as `{ s32 t = sz + sz; obj->sz = vz - (sz - t); }`. flow counts references before combine, which
   folds this back to the same `addu $v1, $t0, $v1`: the product's quantity now has 7 references (14/22, between the
   y value's 10/18 and the z table value's 10/14), so it takes `$v1` and the flags load gets `$a0`.

Each alone: 1 scores 60, 2 scores 25 (with the staged sums). `sz = -sz; obj->sz = vz - sz;` adds two references
(8: 24/22 outranks the z table value and swaps `$v0`/`$v1`, 40); the doubled temporary adds exactly one. The copies
must be in the stores' order (`vx; vz; vy` with the fused sums: 60), and the extra reference on the x and y sums too
breaks it (210). decomp-repair `fused_axis_sum_extra_reference` emits the fused form with the extra reference on each
axis in turn; `sum_extra_reference` offers the extra reference on any single `a - -b` sum.

Failed experiments that would otherwise be repeated:

- A `do {} while (0)` around the z read and product gives the z product the refs it needs and every register comes out
  right, but the loop notes split sched2's region and the order breaks (270; every single-fence placement on the 25
  source scored 420 or worse).
- 550 orders of copies, sums and stores after the products, flags read into a local at every place, spelling the z
  product as `t = z >> 5; t *= scale;` or `scale * (z >> 5)`, `+=` sums: none below 25.
- prove_chain over every family from the 25 source: 2,080 children, none better.
- The native SN64 build 0001 frontend (`cc1-native`) refuses a declaration after a statement
  (`s32 r = a * a;` mid-block) that `cc1n64.exe` under wibo accepts; wrapping it in its own `{ }` compiles the same
  bytes under both. With wibo stalled, judging only worked that way.

What is controlled evidence and what is one function:

Both ablations are controlled (each step toggled from the same source, same judge), and the reference counts and
priorities were read from the compiler's own `lreg` dumps. That the steps only pay together is one function's
evidence; the families emit the combinations so the beam can try them on others.
