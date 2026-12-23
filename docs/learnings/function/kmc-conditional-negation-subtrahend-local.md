---
title: A float picked with its negation in a subtraction keeps the neg.d in a local of its own (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-23
---

A 558-instruction N64 carousel update (two players, four racers each), `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`.
In its inner loop each racer's x is `base.x - cosineF(angle) * K`, with the product negated for the second player:

    jal cosineF            ; then: copy of the element offset into $s0, ldc1 K, lwc1 base.x
    cvt.d.s; mul.d         ; product
    beqz $s5, L            ; delay slot: cvt.d.s base.x
    neg.d $f0, $f0
    L: sub.d $f0, $ft0, $f0

Judged with the app's judge (fast_judge.py, confirmed by compile_and_diff):

- `d = cosineF(angle) * K; if (i != 0) { d = -d; } o.pos.x = v.x - d;`: 2819. The base load falls after the branch,
  and the frame loses a copy slot.
- `d = cosineF(angle) * K; o.pos.x = v.x - ((i != 0) ? -d : d);`: 565. `fold` distributes the subtraction over the
  `?:` (fold-const.c, the `COND_EXPR` operand case, with the base in a `SAVE_EXPR` so it loads before the branch) and
  turns `x - -d` into `x + d`: `add.d` in one arm, no `neg.d`.
- The negated arm as an assignment, `(i != 0) ? (negated = -d) : d`: 265. `fold` leaves a `MODIFY_EXPR` arm alone.
- Also moving `d = ...` into the subtraction as a comma operand, `o.pos.x = v.x - (d = cosineF(angle) * K, (i != 0) ?
  (negated = -d) : d);`: 0. The store's address is now computed before the call. Its loop copy crosses the call (`$s0`,
  as in the target).
- The same with `(d = -d)` in the arm instead of a separate local: 120, three rows. The copy of the element offset sits
  below the multiply. sched1 boosts an insn whose destination pseudo is set once (`birthing_insn_p`, sched.c). With the
  separate local, sched1 left the copy right after the call, as in the target.

Failed experiments that would otherwise be repeated: no pure expression keeps the negation. `fold` strips same-mode
conversions and `NON_LVALUE_EXPR` before the `x - -B` test. `d * -1.0` stays a `mul.d`, and `0.0 - d` a `sub.d` from
zero (IEEE). `x * 1.0` folds away. A local `x = v.x;` as the minuend is still distributed (only the `SAVE_EXPR` is
skipped), and as a separate statement it moves the load after the branch. `const` on the read-only tables and
declaration order of `d` changed nothing. prove_chain over 200 families from the 120 source found no child.

decomp-repair rule `conditional_negation_subtrahend_local` (#5027) makes both steps from the 565 source. The
statement form (2819) waits on a loop-aware `never_read_after` (repair request 1798033010-431e).

This is one function.
