---
title: a command byte tested in the local m2c reuses for a goto join's value; split it, then weight the join's set
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
---

What the function looked like: a 40-instruction N64 display-list helper that swaps the bytes of the low halfword of
one command word (command 5) or of two (commands 6 and 7), then returns 2. The 05 arm computes the three parts
(`w & 0xFF00`, `w & 0xFF`, `w & 0xFFFF0000`) and jumps into the 06/07 arm's second-word tail (`j` into the middle:
the shared combine). m2c's draft keeps that as `goto block_4` with the parts in locals; one local, `var_v0`, holds
both the entry test (`var_v0 = w & 0xFF000000; if (var_v0 == 0x05000000)`, then `(var_v0 == 0x07000000) |
(var_v0 == 0x06000000)`) and the high half at the join. The saved best was 15: three register rows, the join value in
`$a0` (where the target keeps the command byte) instead of `$v0`.

The source change and measurements (isolated judge = app judge):
1. The test in a local of its own (`top = w & 0xFF000000;`): 15 -> 75 alone. The join value now gets `$v0`, but the
   join's `mid` (priority 1.00) skips `$v1` because the lower-priority join value (0.60) prefers `$v1`: global.c ORs
   a dying source's preferences into a destination it does not conflict with (the loop over REG_DEAD notes in
   `global_alloc`), and `w`, which prefers `$v1` through the other arm's `andi $v1, $a1, 0xFF00`, dies into the join
   value at `hi = w & mask`. `find_reg`'s first pass then leaves `$v1` to the preferring pseudo and three more pseudos
   shift (`$t0` for the pointer).
2. One `do { } while (0);` around the 05 arm's `var_v0 = temp_a1 & 0xFFFF0000;` (or around the other set, or the
   combine; eight placements were exact): 15 alone, 0 after step 1. The loop-depth weight puts the join value above
   `mid`, so it takes `$v0` first and `mid` gets `$v1`.

Library: `split_integer_phase` makes step 1 (`__repair_phase_var_v0`) and, from there, `fence_edge_in` makes step 2
(it pulls the set into the neighbouring `do { var_a2 = ...; } while (0);`). A greedy `prove_chain --families all` finds
nothing (the split is worse), and `--combine 10` does not reach it either: the split child is demoted ("a block-local
value made global") and has 15 differing rows, so it is not among the 10 composed. Named to the two families,
`--combine` gives `fence_edge_in+split_integer_phase 0`. Repair list request 1797894727-f10a asks for the pair as one
child.

Failed experiments that would otherwise be repeated: clean rewrites with expressions (`*p = (w & 0xFFFF0000) | ((w &
0xFF00) >> 8) | ((w & 0xFF) << 8)`, if/else, a switch, inline helpers) 925-3900: single-set temporaries fold back into
one expression and the arms stop cross-jumping. Plain multi-set `mid`/`lo`/`hi` locals per arm: 35-50 (`hi` ties to
`w`). In-place combines (`hi |= ...`, `mid >>= 8`): 55-920. Every operand order of the join's `|` chain and every
statement order of the two parts blocks on the split state: no better than 75.

What is controlled evidence and what is one function: one function; the global.c preference merge is read from the
compiler's source and the `.greg` dump (`;; 78 preferences: 2 3`), the weight effect is measured.
