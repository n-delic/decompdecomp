---
title: IDO -O1 float raised to the eighth power is one nested compound assignment, and its exponent loop has a local of its own
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 244-instruction N64 audio function, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`: the per-sample
rate of a volume ramp, `(target / volume) ^ (1 / count)`, by a log table and repeated squaring, then raised to the
eighth power. It is the SDK's audio library compiled into the game (the envelope mixer's rate helper), and its matched
callers and helpers sit beside it. The target saves `$f20` and `$f22`, squares three times, and stores each product to
the same stack slot; ours (the saved best, 1520) saved no float register and spilled to two extra slots.

The source change, and the measured result before and after (scores, the judge used):

Written from the library's shape, in the frame's slot order, it was exact at the first compile (`compile_and_diff`: 0).
The saved best was then taken apart to see which differences mattered. In the order a greedy search meets them
(`fast_judge.py`):

| edit, on top of the ones above | score |
|---|---|
| saved best | 1520 |
| `t1 = v * v; v = t1; t2 = v * t1; v = t2; t3 = v * t2;` -> `v *= (v *= (v *= v));`, `v` read after it | 1121 |
| search leftovers dropped (a goto whose flag is always 0, a value copied through two locals) | 643 |
| the word struct copied from the table read as an `f64` array, not `*(f64 *)((u8 *)t.m + i * 8)` | 342 |
| `x = x / f(..)` -> `x /= f(..)` (the call's result waits in `$f20`) | 77 |
| the parameter reused as the exponent (`arg2 = (s32) f(..)`) -> a local of its own | 79 |
| the locals in descending `spXX` order | 0 |

The saved best was also unfaithful: it never stored the third product, so its `return (s16) v` returned the fourth
power. Three stores to one slot in the target show it.

In the library: rules `ido_float_power_nested_compound` and `ido_parameter_bit_loop_own_local` (decomp-repair #4161).
With them `prove_chain.py --families all` goes 1520 -> 1121 -> 645 -> 342 -> 77 -> 6 -> 0 by itself, through
`prelude_pointer_inline`, `shadowed_local_switch_trim`, `self_assign_compound` and `ido_sp_frame_gaps`; without them no
single child of the 988 offered was seen to improve on 1520 (400 judged).

Failed experiments that would otherwise be repeated:

- From the saved best every edit but the first is no better or worse alone: `x /= f(..)` 1646, the exponent's own local 1726,
  the locals' order 2029, the leftovers dropped 2430, the `f64` table 1520. Start with the power.
- Keeping the third temporary (`t3 = (v *= (v *= (v *= v)));`): 1529.
- The nested form with the three temporaries still declared: the same 1121 at first, but 380 instead of 0 once the rest is
  right (each unread local keeps a frame home at `-O1`).
- The struct of words in place of the `f64` table with everything else right: 301. It lands four bytes off, since
  only the `f64` array is aligned to eight.

What is controlled evidence and what is one function:

One function. The table and the subsets are measured in the isolated judge, the 0 by the app. Why the nested form keeps
each inner product in a saved float register across the store is a hypothesis (IDO has no source here): the value of an
assignment expression is an operand of the next one, so ugen holds it instead of reloading the variable's home.
