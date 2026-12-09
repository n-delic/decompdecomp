---
title: SN64 GCC 2.8.1: a for loop's copied test re-emits i = 0 after the preamble; an invariant set inside the test after the compare restores the order
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

An 803-instruction N64 animation sampler (unrelocated overlay), SN64 GCC 2.8.1 with the flags above. It has two
counting loops of this shape in the target:

```
lw    a2, 8(s2)        ; keys = track->rotKeys
move  s1, zero         ; i = 0
li    v0, -2
blez  s6, .Lend        ; n <= 0
and   a0, v1, v0       ; base = w & ~1 (delay slot)
move  v1, a1
.Ltop: lw v0, 0(v1)
beqz  v0, .Lnext
addiu s1, s1, 1        ; i++ in the first skip branch's slot
andi  v0, v0, 1
bnez  v0, .Lnext
nop                    ; this slot stays empty
lhu   v0, 6(s2) ; addu a2, a2, v0
.Lnext: slt v0, s1, s6
bnez  v0, .Ltop
addiu v1, v1, 4
```

The source change, and the measured result before and after (scores, the judge used):

- `i = 0; base = w & ~1; if (n > 0) { do { i++; if (..) ..; kp++; } while (i < n); }` puts the preamble in the
  target's order but reorg fills the inner `bnez` slot with the loop test's `slt` (no `nop`): 2 rows per loop.
- `for (; i < n; i++)` (or `for (i = 0; ...)`) leaves that slot empty: jump.c's copied entry test adds a
  `NOTE_INSN_LOOP_VTOP` after the continue label, `mostly_true_jump` then predicts the skip branches taken, the
  first one takes `i++` from its target thread and the second finds `i++; slt` there and can take neither. But
  combine folds the copied `slt t, i, n; beqz t` into `blez n` from three insns (`i = 0`, the `slt`, the jump) and,
  because `i` is still live, re-emits `i = 0` at the `slt`'s position: after `li -2; and`. sched breaks the tie by
  insn order, so ours is `li; and; i = 0` (and reorg puts `i = 0` in the `blez` slot): 14 reordered rows, 420 points.
- `s32 c; ... for (i = 0; c = i < n, base = w & ~1, c; i++)` (the invariant assigned inside the test *after* the
  compare) puts the copied test's `slt` before the `li; and`, so the re-emitted `i = 0` lands first; loop.c hoists the
  in-loop `base` and cse2 drops it as redundant. Both loops this way: 420 -> 0, byte-identical in the app's judge.
  One loop alone: 3240 / 3180 (local fast judge, 20 rows of it the overlay's literal floats).

decomp-repair family `for_test_invariant_comma` (RetroReversing/decomp-repair#2828) makes this rewrite; its first child
was the match from the 420 before-state.

Failed experiments that would otherwise be repeated:

- Any order of `keys = ..; i = 0; base = ..;` before the `for`: combine always places `i = 0` at the `slt`.
- `base` before the compare (`for (i = 0; base = w & ~1, i < n; i++)`), in the init (`for (i = 0, base = ..; ...)`),
  after the loop, or in the body: no change, or worse (4250 / 4530).
- `arg0 > i`, `(arg0 > i) != 0` or a stored flag `c = arg0 > i` as the test: the MIPS `sgt` expander and
  `gen_int_relational` always turn it into `lt i n`, so the `sgt_si` pattern (which would let combine fold
  `0 < n` from two insns, leaving `i = 0` in place) is never reached.
- A guard `if (n > 0)` around the `for`, with or without `i = 0` inside: the copied test is not folded across the
  guard (cse cannot validate `lt (const 0) n` for `slt_si`), so an extra `slt; beqz` remains.
- do-while spellings (`continue`, nested ifs, `goto`, `while (kp++, i < n)`, `++i < n`, i++ at the bottom): the slot
  gets the `slt` or a `bnel` with `i++`.

What is controlled evidence and what is one function:

One function, two loops of the same shape; every step was measured with the function's own profile and the last one
confirmed byte-identical by the app. The reorg/combine/sched explanations come from the `.combine`, `.sched2` and
`.dbr` dumps of the candidates and reading gcc-2.8.1's reorg.c (`mostly_true_jump`, `fill_eager_delay_slots`),
combine.c (PARALLEL split re-emitting the kept set at i2) and sched.c (`rank_for_schedule` ties on LUID).
