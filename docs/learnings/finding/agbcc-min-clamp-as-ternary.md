---
title: agbcc min clamp written as one ternary into one variable
kind: finding
compiler: old_agbcc
evidence: observation
date: 2026-12-23
---

A GBA routine (50 instructions, old_agbcc `-mthumb-interwork -O2`) lowers a byte record field by an argument, clamped
to the field's distance above one of two thresholds (or to the field), and returns the field. The arms share their tail
after cross-jumping, so m2c drafts a `goto` with a copy-and-clamp local per arm.

The source change, and the measured result before and after (isolated judge, confirmed by the app):

- Each clamp written `amount = amount > lim ? lim : amount;`, one variable, the `u8` parameter itself: 0.
- The other order, `amount < lim ? amount : lim`: 190 (register rows).
- `if (amount > lim) amount = lim;`: 2160.
- The clamp result in a separate local instead of the operand: 55, register rows only.
- From the saved m2c best (355): ternaries alone 385; with the argument alias dropped and the cached field re-read the
  register rows are 55, and `scratch_merge` closes them.

The library's `clamp_copy_local_ternary` rule writes the ternary; `prove_chain.py --families all --combine 10` from its
child reaches 0 with `narrow_widening`, `frame_copy_local_fold` + `product_inline` and `scratch_merge`.

Failed experiments that would otherwise be repeated: caching the record byte in a local for all the tests (800).

One function; the rows above are controlled edits of that one source.
