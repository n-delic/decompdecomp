---
title: SN GCC 2.8.1 product constant placement and a four-case ladder drafted by m2c
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
a 414-instruction N64 record generator (per-function profile `sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300
-mhard-float -mfp64`). Saved best (m2c draft) scored 80.

The source change, and the measured result before and after (scores, the judge used):

1. m2c's compare tree with a `goto` into one shared `t = f(v); x = (s8) ((u8) x + t);` is a four-case `switch`
   with that add in every case (cross-jumped by GCC): 80 -> 40. Case blocks then come out in source order.
2. `((rand(3) + 1) * 1000) * (x + 3)` is `(x + 3) * 1000 * (rand(3) + 1)`: 40 -> 0. The constant is written on
   the plain factor and GCC moves it onto the call's result (`sll; subu; sll; addu; sll`, `mult $s0, $v1`).

Failed experiments that would otherwise be repeated: `(x + 3) * ((rand(3) + 1) * 1000)` scores 80, the two factors
held in typed locals 40 to 380 for every width tried.

What is controlled evidence and what is one function: one function. decomp-repair rules
`m2c_four_case_ladder_shared_add_switch` and `product_constant_to_other_factor` do each step.
