---
title: under -g, float constant registers survive an if/else only when each arm has its own call
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 203-instruction HUD drawer: many `jal`s to a sprite routine with `f32` arguments, the constants kept in `$f20`,
`$f22`, `$f24` within each block and loaded again (`lui`/`mtc1`) after each join.

The source change, judged by the app's judge (machine draft 5160 under `-O2`; with `-g` added and the if-ladder as a
`switch`, 1250; exact 0 at the end):

- A float chosen by `if`, then passed to one call: `lui $at; mtc1` into a float register, then `mfc1 $a1`. The target
  loads `$a1` with `lui` directly: write the whole call in each arm.
- A pointer chosen by `if`/`else`, then passed to one call after the join: the later constants are loaded again
  (`lui $a3` where the target has `mfc1 $a3, $f22`). Write `p = A; draw(p, ...);` in one arm and `p = B; draw(p, ...);`
  in the other: each arm reuses the registers, and jump2 merges the calls back into one tail.
- `draw(A, ...)` and `draw(B, ...)` in the arms, without the local, merges later: `$a1`/`$a2` are set before the load of
  `$a0` in each arm (730).

A ternary in the argument list was not enough (405). `prove_chain.py --families all --flags '... -g'` reaches 0 from the
draft by itself (`selected_value_tail_into_arms`, then `range_assignment_switch`), so no new repair is needed; only
the profile is.
