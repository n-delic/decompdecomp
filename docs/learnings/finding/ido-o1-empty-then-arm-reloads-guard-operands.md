---
title: "IDO -O1: a guard's float operands read back from the stack in the body: an empty then arm, if (a < b) { } else { ... }"
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the code looked like: a 79-instruction N64 function that scales a value by a pitch. The target tests two float locals
(`lwc1 $f16, 0xc($sp); lwc1 $f10, 4($sp); c.lt.s $f10, $f16; bc1t`) and the body loads both again (`lwc1 $f8, 4($sp)`,
`lwc1 $f10, 0xc($sp)`). m2c writes `if (!(a < b)) { body }`, and the body then uses the comparison's own registers.

The source change, and the measured result (the app's judge):

- `if (a < b) { } else { body }`: 1625 -> 20. The body's first product with its operands exchanged: 0.

Failed experiments: a bare label in the body gives 1140 (the first statement is then scheduled apart from the rest); exchanging
the product alone 1630; the `sub` as the second operand of its product 320.

What is controlled evidence and what is one function: one function, each step scored alone. That the label between the arms
ends the basic block is a hypothesis. decomp-repair rule `ido_float_guard_empty_then` (#3917).

The same pull request has three other `-O1` steps measured on this game: an inner `loop_N:` counted goto as a `for`
(`goto_counted_run_for`, 60 -> 0), a sparse `switch` with an empty middle `case` out of m2c's `!=` ladder
(`nested_ne_empty_case_switch`, 2005 -> 477, then 0), and a display-list packet written store, step, store in the block its
macro opens (`ido_packet_declared_scope`, 420 -> 0).
