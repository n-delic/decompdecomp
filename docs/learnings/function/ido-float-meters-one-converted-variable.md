---
title: IDO -O3 clamped float meters keep every converted value in one variable
kind: function
compiler: ido-5.3 -O3 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-16
---

What the function looked like: a 227-instruction N64 status-bar routine (`void f(void *arg0)`) that draws three meters
with one 13-argument call each. Each meter converts a count to `f32` (the first two `(u32) (b - a) / 9765U`, the third
a `u64` product divided twice, through `__ull_to_f`), clamps it and passes `value / 288.0f`. The first meter rounds its
value up to 64, 128, 192, 256 or 288 in a second variable. The saved best held at 50 through several agents' sessions:
every instruction right, ten register rows, `$f0` and `$f2` exchanged in the second meter (the target converts into
`$f2` and loads `288.0f` into `$f0`; ours the other way round).

m2c named the second meter's value after the first meter's *result* (`var_fv1`, which the first block keeps in `$f0`)
and the third meter's after a fresh local (`var_fv1_2`). The first meter's converted value (`temp_fv1`) is in `$f2`.

The source change (app judge, `compile_and_diff`):

1. The second meter's assignments and reads of `var_fv1` (from `var_fv1 = (f32) ...` to its call) written as
   `temp_fv1`: 50 -> 135 alone (the third meter then swaps instead).
2. `var_fv1_2` merged into `temp_fv1` (its declaration dropped): 50 -> 50 alone (`float_local_merge` already offered it).
3. Both: exact (0).

So the original wrote every converted value in one variable, and IDO 5.3's allocator (not public; a hypothesis read
from the output) colours a user variable's later assignment webs like its first. decomp-repair `float_web_rehome`
moves one assignment web of a float local into another float local that is dead over it, alone and together with the
later float locals that can then share it; the combination is one child, since the move alone is worse.
prove_chain from the saved best (400 of 658 children judged) found no step; the move was not among the children of the
saved best, only the neutral merge was.

Failed experiments that would otherwise be repeated (earlier agents' notes): a separate `f32` local for the second
meter (135, 1625); the clamp order swapped in the second meter (75); `extern s8` / `u32` globals (250 / 50);
declaration orders of the three floats (50, no effect); `s64` product (350); an extra temporary copied into `var_fv1`
(200).

What is controlled evidence and what is one function: the scores are the app's judge on this one function; the rule
about IDO's colouring of one variable's webs is a hypothesis from this function.
