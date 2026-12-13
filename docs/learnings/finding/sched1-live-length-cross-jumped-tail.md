---
title: sched1 live length cross jumped tail
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

The rule, read in the compiler's source (`global.c`, `sched.c`, `jump.c`, `toplev.c` of the 2.7.2 tree) and
measured in one function's `-df` dumps (`passes.py --save`):

- global.c orders allocnos by `floor_log2(n_refs) * n_refs / live_length * 10000 * size`, ties by lower regno.
- The live length it divides by is **not flow's**: sched1 recounts it (`sched_reg_live_length` replaces
  `reg_live_length`), in units of two per instruction. The `Register N used .. across L insns` lines of the
  `.lreg`/`.greg` dumps show it; the `.flow` dump's numbers are about half and are not the ones that decide.
  (An earlier note on this function, `quad-emit-scaled-colours-hoist-priority.md`, reasoned from flow's 612/611/610;
  the deciding values were 1070/1068/1066.)
- So the instructions that move a tie are the ones present **at sched1**: an extra instruction that combine folds
  (a redundant mask, a shift pair, a sign-extension round trip) never reaches it, and one that survives to the
  output changes the code too.
- The last jump pass (jump2, `jump_optimize (insns, 1, 1, 0)`, run whenever optimizing) cross-jumps: it compares the
  instructions before an unconditional jump with those before its target label, after reload (hard registers,
  `rtx_renumbered_equal_p`), and keeps one copy. A statement written at the end of both arms of an `if`/`else`,
  setting the same variable from the same source, is two instructions for sched1 and the allocators and one in the
  output.

The source change, and the measured result before and after (scores, the judge used):

In a 4731-instruction N64 quad emitter (function entry `quad-emit-scaled-colours-cross-jumped-read.md`), ten
loop-hoisted matrix-element addresses tied at priority 28 (three refs, `30000 / 1070`), and the target needed the
first to drop to 27 (live length 1072) while the next stayed at 28: exactly one more sched1 instruction inside the
loop and none in the output. `tq = D_80092E48;` at the end of both arms of the `if`/`else` before
`if (tpage == tq && ...)` (with `s32 tq`) did that: app judge 905 -> 0. The same statement with `s16 tq` (2335) or
`u16 tq` (200) is not equivalent at sched1 (an extension is shared or added), and a duplicated multiply in a clamp's
arms (two and more instructions each) overshot: 1310.

Failed experiments that would otherwise be repeated:

- Extra instructions that combine removes (masks, `(x << 16) >> 16`, casts): unchanged.
- An instruction kept to the output (`(z0 << 1) > 0` in the depth test): allocation fixed, the `sll` stays: 105.
- A constant held in a local so that, unallocated, reload would substitute it and delete its set: the local was
  short-lived inside the loop, so its priority (above 100) won a register and the `li` stayed: 300.

What is controlled evidence and what is one function:

The pass behaviour is read from the compiler's source and the dumps of this compile (controlled for this source).
That a cross-jumped duplicate adds exactly one sched1 instruction and leaves the output unchanged is verified by
the judge on one function. The repair family `join_test_global_read_arms` (decomp-repair) writes it for a global
tested right after an `if`/`else`.
