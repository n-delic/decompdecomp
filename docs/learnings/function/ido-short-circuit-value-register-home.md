---
title: an IDO short-circuit value written by m2c as a register local, and the register home it frees
kind: function
compiler: ido-5.3 -O1 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-16
---

What the function looked like: a 115-instruction N64 game-type check. It calls a lookup, returns early on two tests,
then switches on a byte field: case 1 returns `(g() == d08()) & 0xFF`, case 2 calls three helpers and returns the
value of `(x >= T->limit || x >= y) && T->id == z`. The target saves `$s0`-`$s5`; the switch value and the boolean
value both live in `$s5` (`sltu $s5; xori $s5; bnez $s5` / `sltu $s5; xori $s5; beqz $s5` / `xor $s5; sltiu $s5`,
then `andi $v0, $s5, 0xff`). Case 1 keeps its call result in `$s1`, case 2 its results in `$s2`, `$s3`, `$s4`.

m2c's draft (saved best, 50): five `register` locals in the order s0, s1, s2, v, s3, with the chain written
`v = A; if ((v != 0) || ((v = B, v != 0))) { v = C; } return v & 0xFF;` and one local `temp_s1` for both arms' `d08()`
result. The ten differing rows were registers only: `v` took `$s3` and the case-2 call result `$s1`.

The source change (app judge, byte-identical):
- the chain written as the expression, `return ((A || B) && C) & 0xFF;`, and the `register` local `v` removed: IDO
  evaluates a short-circuit value into one compiler temporary, which takes a saved register after the declared
  `register` locals (here `$s5`, the same one the switch value used);
- case 2's `d08()` result in a `register` local of its own, declared where `v` was (so the declaration order is
  s0, s1, s2, the new local, s3): under IDO `-O1` each declared `register` local takes the next saved register in
  declaration order.

Measured: the fold alone 50 -> 290 (one register home fewer, every later local moved down), the split alone 50 -> 254
(six homes plus the switch temporary: `$s6` and a larger frame), both together 0. Neither half is visible to a greedy
chain, so decomp-repair `short_circuit_value_fold` offers the fold alone and the fold with each arm-local web split as
one child.

Failed experiments: reusing `v` for the switch value (`v = p->kind; switch (v)`) gave a copy `move $s6, $s5` and the
larger frame (344).

What is controlled evidence and what is one function: one function; the rule that an IDO `-O1` `register` local takes
a saved register in declaration order is the project's earlier observation, and the boolean temporary's register after
them is what this function shows.
