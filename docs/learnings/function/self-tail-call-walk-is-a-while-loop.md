---
title: self tail call walk is a while loop
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

An N64 tree walk of 17 instructions (`if (node->child == NULL) return node;`, then on to the child or to the
child's first item), gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, judged by the app. The target jumps back to
its own entry with `j f; nop`, which reads as two tail calls.

Source change and result: the two `return f(...)` calls written as `while (node->child != NULL) { if (!(node->flags
& 1)) { node = node->child; } else { node = *node->child->items; } } return node;`. Recursive source with the right
loads: 845. The loop: 0. The loop with the arms in the other order: 380 (decomp-repair `else_single_arm_swap` gets
it to 0). The loop under `-O2` without `-g`: 435 (empty delay slots missing). The saved best had also lost one load
(`(x)[2]` for `*(x)[2]`).

Failed: the recursive form under either profile (1060 under the old profile with the lost load).

One function; the rewrite is decomp-repair rule `self_tail_call_while_loop`.
