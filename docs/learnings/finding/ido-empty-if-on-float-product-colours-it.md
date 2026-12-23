---
title: IDO uopt colours a float product only when it lives across blocks; an empty `if (t) {}` on it makes that boundary with no instruction, moving it from a ugen temporary into $f0
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-23
families: [ido_float_sum_lead_product_live_across_empty_if]
---

What the function (or case) looked like and the exact compiler and flags:

An N64 setter of a float global (77 instructions, the flags above) that ends
`G = (mode * 40.0f + coin + health * 20.0f) / 100.0f;` after a clamp `if (health < limit) { health = 0.0f; }`.
The saved best (40, frame and stack rows already exact) differed in 8 float register rows in that last block: the
target computes `mode * 40` into `$f0` and `health * 20` into `health`'s own `$f2`
(`mul.s $f0, $f4, $f12; ..; mul.s $f2, $f2, $f6`), so its ugen temporaries start at `$f6` (20.0), `$f16` (100.0),
`$f8`, `$f10`, `$f18`. Ours put `mode * 40` in a ugen temporary (`$f6`) and every later temporary moved one slot.

The rule (checked with `passes.py`, which prints uopt's colouring from the `ido-7.1-listing` build):

- uopt colours only values that live in more than one block; a product used only in its own block is left to ugen,
  which hands out `$f4, $f6, $f8, $f10, $f16, $f18` in turn. A named local does not change that (it is
  copy-propagated away), nor does `register`.
- `t = mode * 40.0f; if (t) {}` ends a block after the product and the empty `if` is removed later, so nothing is
  emitted, but the product now spans two blocks and is coloured: `passes.py` lists `(modeTerm * 1536) -> $f0
  (priority 1.5, size 2)`. `$f0` is free because the zero constant's range (also `$f0`) ended at the clamp.
- With it, `health *= 20.0f` in place gives `mul.s $f2, $f2, ..` and the 20.0 load stays after the first product,
  because the `if` put it in the new block. Without the `if`, the same `*=` moves the 20.0 load (940).

This is the float twin of `ido-empty-if-on-call-result-makes-v0-busy.md`: there the empty `if` on a call result
makes `$v0` busy in a block; here it makes a value cross a block so uopt colours it.

The source change, and the measured result before and after (scores, the judge used):

From the saved best (40; fast_judge, then the app's `compile_and_diff`):

```c
{
    f32 lead = modeTerm * 40.0f;
    if (lead) {}
    healthTerm *= 20.0f;
    gFireBaseChanceMode1 = (lead + coinTerm + healthTerm) / 100.0f;
}
```

**40 -> 0**, byte-identical (the app recorded the match). The earlier `do { do { limit = 0.0f; } while (0); } while (0);`
fence was no longer needed: a plain `limit = 0.0f;` is also 0. decomp-repair rule
`ido_float_sum_lead_product_live_across_empty_if` (RetroReversing/decomp-repair#4754) makes this rewrite from the
40 shape (one child, judged 0; no child on the matched C).

Failed experiments that would otherwise be repeated:

- Each edit alone: the empty `if` alone 35 (`mode * 40` now in `$f0`, the health product still a temporary);
  `health *= 20.0f` alone 940; `mode *= 40.0f` with `if (mode) {}` 1085 (hoists the multiply above the clamp).
- A named product local without the `if`, `register`, reusing `limit` for the product, a dead second use of it:
  all 40.
- `if (health) {}` after `health *= 20.0f` as well: 115 (it forces another coloured value).

What is controlled evidence and what is one function:

The mechanism is controlled on one function: `passes.py` shows the product appear in uopt's colouring list only
with the empty `if`, and the register rows follow it. A float result in `$f0`/`$f2` that no named value explains, in
a block after a join, is the sign to look for a value that crossed a block in the original source.
