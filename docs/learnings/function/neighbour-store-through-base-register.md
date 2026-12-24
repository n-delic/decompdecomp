---
title: a zero store to a neighbouring symbol goes through the register that already holds the buffer
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-24
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu text builder that fills fixed-size lines of one buffer through a saved register (`addiu $s1, $v1, %lo(buffer)`)
and clears the third line with `sb $zero, 0x40($s1)`. m2c names that byte as its own symbol (`D_x = 0;`), and a saved best
had gone on to `(*__base_D_x) = 0;` with the pointer set in only one arm of the `if` (uninitialised in the other, one more
saved register). sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64.

The source change, and the measured result before and after (scores, the judge used):

`buffer[0x40] = 0;` in both arms: 376 -> 0 from the saved best, 500 -> 0 from the draft spelling (app judge). The
decomp-repair rule `neighbour_store_through_base_register` writes it from the target's base register and offset.

Failed experiments that would otherwise be repeated:

prove_chain with every family, 400 judged children from the `D_x = 0;` spelling: no child under 500. Passing the unused
parameter on to the first callee or folding m2c's `var_a0`/`var_a1` tail temporaries changes nothing alone (376).

What is controlled evidence and what is one function:

One function.
