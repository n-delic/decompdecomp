---
title: A four-arm table lookup scaled by a float field stores in every arm (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
families: m2c_negated_guard_ne_ladder_flip, call_result_join_narrow_cast, float_load_after_arm_call, store_tail_into_arms, single_use_inline, join_tail_arm_inline
---

What the function (or case) looked like and the exact compiler and flags:

A 172-instruction N64 gear-ratio selector, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. A guard
(`(a == 1 && b == 1) || (a == 2 && b == 2)` and a float field above `40.0f`), then an `else if` on a halfword
mode (`== 1`, `== 2`, else). Every arm calls one table lookup with the same arguments but the table (`+0x464` or
`+0x460`) and scales the `s16` result by a float field of the record's first pointer (`0xBC`, `0xB0`, `0xB4`,
`0xB8`). After the arms, `p->f458 *= 0.925f` under a second guard. The target's tells:

- each arm ends `jal; sra $a2; lw $v1, 0($s0); lwc1 $fv0, K($v1); j join; sll $v0, $v0, 16` and the join starts
  `sra $v0, $v0, 16; mtc1; cvt.s.w; mul.s; swc1 0x458`: the arms' identical tails were cross-jumped after
  allocation;
- the closing guard reloads `0x458` (`lwc1 $fv0, 0x458($s0)`) right after storing it: cse never saw one store at
  a join, because each arm had its own;
- the float is loaded after the call into `$f0`, with no `sdc1 $f20` in the prologue.

The source change, and the measured result before and after (scores, the judge used):

m2c's draft (saved best 5427) had `if (!(C)) { t = mode; if (t != 1) { if (t == 2) {..} else {..} } else {..} store }
else {..}`, `var_v0 = f(..) << 0x10;` (the join's `sra` dropped), the float read before the call in three arms,
and one store after the arms. Written plainly from the target (fast_judge, then the app's judge):

- `if (C) {..} else if (mode == 1) {..} else if (mode == 2) {..} else {..}` with `f = (*p)->K` after the call,
  one store after the arms, the guard as `b == m`: 1950 (the app recorded 2090);
- the guard's second compares written with the literal (`b == 1`, `b == 2`; `b == m` lets the guard fold into
  `(m - 1) < 2`): 840;
- the store in every arm, `p->f458 = (*p)->K * f(p, ..);`: 0. With an `s16 v` local, `v = f(..); p->f458 = (*p)->K *
  v;` is also 0; the reversed product (`f(..) * (*p)->K`, `v * K`) is 30 (`$f0`/`$f2` swapped).

On m2c's own spelling the edits only pay off together (2^4 grid): with the cast fix, outer flip alone 1135 -> 2175,
inner flip alone 2115, both 35; then the arm stores 0.

Failed experiments that would otherwise be repeated:

- `prove_chain --families all --max-judged 0` from the saved best stalled at 2242 (block_tail_into_if_arms,
  narrowed_call_argument, branch_orientation took single flips and re-cast an argument to `(s32)`).
- `branch_orientation` offers one if/else flip per child; the outer flip with the one nested in its arm is one
  child only in `m2c_negated_guard_ne_ladder_flip`.
- Comparing to the reloaded field (`p->a == 1 && p->b == p->a`) is 1950 like the local; only the literal moves it.

What is controlled evidence and what is one function:

One function. The rules' children were checked against the hand edits with an already built `decomprepair`, and
`prove_chain` with them and `store_tail_into_arms` (`--combine 8`) reaches 0 from the saved best:
5427 -> 1585 -> 615 -> 0 (decomp-repair #4617).
