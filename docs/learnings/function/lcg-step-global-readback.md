---
title: An LCG step stored to its global and read back, under IDO 5.3
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 22-instruction random-number helper in an N64 shooter: `seed = seed * 0x41C64E6D + 0x3039`, then
`((seed >> 16) & 0x7FFF)` converted unsigned to float (`bgez` plus a 2^32 bias) and divided by a float global.
The project's profile was ido-7.1; the function matched under ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul (applied per function through a compiler_experiments trial and suggest).

The source change, and the measured result before and after (scores, the judge used):

m2c's saved best (base-pointer local, `122612805 * x * 9`, a `& 0xFFFFFFFFFFFFFFFFu` mask and a hand-written
2^32 fixup) scored 30 under both compilers: the sum, shift and mask sat in t1/t2/t3 instead of t8/t9/v0.
Matching source (app judge 0):

```c
u32 r;
D = D * 0x41C64E6D + 0x3039;
r = (D >> 16) & 0x7FFF;
return r / F;
```

Rows that decided it, all under ido-5.3 with fast_judge:
- the temporary form `t = D*K + C; D = t; r = (t >> 16) & 0x7FFF;` 45; the global read back instead of `t`: 0
  (decomp-repair family `stored_global_readback`);
- the same read-back with the conversion inside the `return` (`return (f32)((D >> 16) & 0x7FFF) / F;`): 40 — the
  masked value needs its own statement;
- the matching source under ido-7.1: 10 (`srl $v0` reuses the destination; 5.3 gives `srl $t9; andi $v0`).

Failed experiments that would otherwise be repeated:

Earlier small-model attempt (13 tries, all ido-7.1/5.3 on the m2c shape): comparing on the masked temp 45, plain
multiply 45, declaration orders 30, converting from the masked temp 880.

What is controlled evidence and what is one function:

One function. The ido-5.3 versus 7.1 register difference for `(x >> 16) & mask` is measured on this function only.
