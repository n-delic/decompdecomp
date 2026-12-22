---
title: IDO -O1, a count-down's trailing pointer and float steps belong in the `for` header after the counter's, and an extra `swc1` goes only with a pool literal
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 function of 127 instructions that fills a ring of vertices (a guarded count-down over records of 0x28 bytes, two angles
stepped per pass, four `f64` pool constants). The saved best, 345, had two faults that hid each other:

- rows at the loop's tail only: `lhu` of the counter before `lw` of the pointer, and the counter's and the pointer's steps
  in each other's temporaries;
- one extra `swc1 $f16, 0x1c($sp)` near the top. Trying to remove it made a halfword the function had just stored
  come back as a load (`sh $t0; lhu $t1` where the target has `andi $t1, $t0, 0xffff`), so earlier attempts put it back.

The source change, and the measured result before and after (scores, the judge used):

Scores are the app's judge run alone (`fast_judge.py`); the final source was then recorded by the app as byte-identical.

1. `if (n != 0) { do { ..; p += K; x += dx; y += dy; } while (--n != 0); }` ->
   `for (; n != 0; n--, p += K, x += dx, y += dy) { .. }`: 345 -> 250. IDO -O1 does the steps in the order written, counter
   first. decomp-repair rule `guarded_countdown_steps_for`.
2. m2c's reused temporary's first store, `t = (f32) (E); s = t;` (with `t` set again later), -> `s = (f32) (E);`, which drops the
   extra `swc1`: rule `reused_float_temp_store_inline`.
3. One of the first two `extern f64` pool constants written as its literal (`6.2831853`). The instructions stay the same, but
   ugen again uses the value it has just stored (docs/learnings/finding/ido-o1-g3-pool-double-extern-blocks-store-forwarding.md).

After step 1, 2 alone is 610 and 3 alone (three constants) is 1150; together they are 0. Without step 1, 2 and 3 give 245.

`double_literal_global` declines -mips1's `lwc1` pairs, so step 3 is on the repair list.

Failed experiments that would otherwise be repeated:

- `n--;` as the first of the do-while's steps with `while (n != 0)`: 1185 (the counter is stored and loaded again).
- All four constants as literals: 150, from the app's linker and not the code. as1 loaded the third constant's second word
  first, so the target's `lui` is named `%hi(D+4)`, and our data at one offset is then "used for two different ROM
  addresses". Leave that one constant `extern f64` (its `%hi(D)` against `%hi(D+4)` row is only a label). On the repair list.
- The fourth constant alone, the one inside the loop, as a literal: 610, no help. Only one before the counter's store counts.
- With step 2 and the externs kept: a typed record for the vertices, the counter's assignment in the `for` header, `n` for
  `n != 0`: all still 610. A chained `y = x = E;` is 1411. `n > 0` is 950.

What is controlled evidence and what is one function:

The table of literals is controlled within this function (one constant changed at a time). That the steps' order gives the
temporaries is known from other IDO -O1 loops; the forwarding rule has now decided two functions. ugen has no source to
read, so why an extern double blocks it is not known.
