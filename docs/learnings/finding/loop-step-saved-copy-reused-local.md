---
title: A loop step saved in a narrow copy because its local is reused costs an andi
kind: finding
compiler: sn-n64-281
evidence: observation
date: 2026-12-23
---

An N64 function (84 instructions), SN GCC 2.8.1 `-G0 -mips3 -O2 -mfp64`. A nested loop draws rows at `x += step`. The
saved best kept the step in an `unsigned short` copy (`c = (s16) v;`), because `v` itself was reused each iteration for
the position passed to a call (`v = x; f((s16) v); x += c;`). That gives an extra `andi` of the step (score 150).

Source change: `f((s16) x); x += v;` with the copy gone (40), then `update_chain_fold` (30) and `fence_strip` (0).
decomp-repair rule `loop_step_saved_copy_forward` (PR 5243) does the first step; `prove_chain.py` finds the other two.
A typed rewrite (2D array of `{row, index}` records, `for (;;)` with a top-tested break for the outer loop) was also 0
at once: a `for` outer loop keeps a bottom test (440), the target tests at the top and jumps back.

One function; observed, not a controlled experiment.
