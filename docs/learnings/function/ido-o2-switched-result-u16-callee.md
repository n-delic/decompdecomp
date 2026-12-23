---
title: IDO 5.3 -O2, register rows from $v1/$t0 for $t0/$t1 on across a call whose result is switched on: the callee returns u16
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-23
---

A 161-instruction N64 polygon clip setup: two counted transform loops, an absolute value against an epsilon, then
`switch (pick(&v[0], &v[1], &v[2], &v[3]))` in one arm. The best was kept under ido-7.1 (827). Under ido-5.3 -O2 the
same C scored 287 with every instruction right: `$v1`/`$t0` where the target has `$t0`/`$t1`, every `$tN` after them one
too low, two spill slots 8 bytes too high, and `$f0`/`$f2` exchanged round the absolute value.

The source change, and the measured result before and after (the app's judge, one edit at a time and together):

| edit | score |
| --- | --- |
| saved C under ido-5.3 -O2 | 287 |
| the callee's prototype `u16` for `s32` | 29 |
| + the three zero stores as one chain | 25 |
| + `if ((x > 0.0f ? x : -x) <= eps)` for the `if`/`else` into a local, without the call-result local | 35 |
| + `s32 r; r = pick(..); switch (r)`, without the ternary | 62 |
| all four | 0 |

- The caller has no `andi` for the `u16` result, and the callee matches with an `s32` return too, so no instruction
  names the type. A register round that starts at a call whose result is tested is the sign.
- The new local must take the float local's place among the declarations (declared last: 56 instead of 25 before the
  chain). One local goes and one comes, so the frame keeps its size.
- The chain's order counts: `m[12] = m[13] = m[14] = 0.0f` is exact, the other orders tried give 2 or 3.
- An early `return` for the outer `if` changes nothing.

By rules alone from the saved C: 287 -> 29 -> 25 -> 2 -> 0 (decomp-repair #5060: `switch_subject_callee_u16`,
`switch_call_local_float_abs_ternary`, then `float_literal_store_triple_chain` and `float_literal_chain_order`).

Failed experiments that would otherwise be repeated:

- `-O3` looked closer (267, and the right `$t0`/`$t1`) and was a dead end: the exact C scores 230 there, and 730 under
  ido-7.1. An `-O3` that repairs registers but adds moves is not evidence for `-O3`.
- With the `s32` prototype: every declaration order, a grid of 288 statement and case orders, pointer locals for the
  arguments, empty `if`s on the float and the result, `-g3`, and every library family (1,300 children, best 230 at -O3).
- What ended it was reading the same function in the public decomp of a sister game on the same engine: its assembly
  is identical but for offsets, and there the callee is `u16`. Look for a sister game before a long search.

What is controlled evidence and what is one function: the edits are measured one by one on this one function. Why the
declared return type moves uopt's registers in the caller is not traced.
