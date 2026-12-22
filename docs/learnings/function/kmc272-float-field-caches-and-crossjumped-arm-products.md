---
title: KMC GCC 2.7.2 float field caches and cross-jumped arm products (170 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 161-instruction float update in an N64 racing game (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's
own profile). One record parameter; a speed clamp with two mirrored top-level arms. Each arm has an inner `if`/`else`
whose then-branch stores a negation, adds `(x - n) * A4 * 694` to a field and copies another field. The target
cross-jumps the two inner then-branches into one shared tail (`.L...534`) and the three `1 / (1 / a + sq / A4)` tails
into another. The saved best (170) had only register rows and one reordered `sub.s`.

The source change, and the measured result before and after (scores, the judge used):

Judge: the app's (`fast_judge.py`, then `compile_and_diff`: 0, byte-identical).

From the saved best, three edits, each worse alone:
- m2c's field caches in the inner arms (`t = *(f32 *)(arg0 + 0x458);` read in the test, after a store to another
  field, and in the else-branch's store) written as the field read at each use, with the single-use difference temps
  inlined: alone 170 -> 435.
- the first arm's product in natural order, `45C + (458 - b) * A4 * 694` (the search had left
  `45C + 694 * ((458 - b) * A4)`): alone 540.
- the opening `do { } while (0)` fence dropped: alone 540.
All three: 0. The block-local negations were not needed from this side.

From a clean rewrite (a typed record, the target's structure, written from the assembly): 400, the only difference
being `x - -b` folded to `add.s` where the target has `neg.s` then `sub.s`. A function-wide `n = -b` read in both
arms: 35 (one global pseudo takes `$f4` where each arm's own quantity gets `$f2`/`$f0`). A block-local
`f32 negated = -b;` in each arm: 0.

Why the field reads: cse knows a store through `arg0 + 0x478` cannot alias `arg0 + 0x458` (same base, disjoint
offsets), so the written reads become one load whose register is reused; the m2c temp is a user variable with a
pseudo of its own. Why the inner products must change together: their tails only cross-jump while identical
(each alone 1440 / 1410, ten extra instructions).

Library: `float_negation_subtrahend_local` (decomp-repair rule, #4104) does the clean rewrite's step (400 -> 0, each
site alone 200). `explicit_loop_backedge` drops the fence and `commute_factor` takes the first arm's product once the
others are in. Two steps are on the repair list: `reload_temp_inline` does not inline a cache across stores to other
fields of the same base (515 -> 380 by hand), and `commuted_factor` offers each same-shape site alone, never both
(30 -> 0 by hand; `--combine 10` did not pair them).

Failed experiments that would otherwise be repeated:

- `prove_chain --families all` (400 judged) and `--fp-flip` (`-mfp64`: 690) on the saved best: nothing.
- A captured `l = c->unk458;` in the clean rewrite's inner arm: 1815 (the arms stop cross-jumping).
- Product-order and fence alternatives on the saved best without the field reads: 190 to 570, never below 170.

What is controlled evidence and what is one function:

One function. The `x - -v` fold to `add.s` is GCC's tree folding and holds for any float operands; the rest
(aliasing by disjoint offsets, cross-jumping only identical tails) is read from the diffs here, not from the
compiler's source.
