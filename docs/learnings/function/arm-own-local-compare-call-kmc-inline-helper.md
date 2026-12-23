---
title: Per-arm compare-and-call leaves the global's lui ahead of the table load (an inline helper called in both arms)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: observation
date: 2026-12-23
---

A 242-instruction function picks a table entry in each arm of an `if`/`else`, compares it with a global and passes it
to a call. The target ends the merged arms with `addu $v0; lui $v1, %hi(G); lw $a0, 0($v0); lw $v0, %lo(G)($v1)`; the
draft with one compare after the join gave `lw $a0; lui $v0; lw $v0` and could not move the `lui`: a label stood between
the load and the compare when sched1 ran (read in the `.sched` dump).

Source change and judge scores:

- compare and call written once after the join: 70 (10 more under the function's old `-mfp64`, one odd FPU register);
- `static __inline__ void changeSound(s32 s) { if (s != G) f(s); }` called in both arms: 0;
- without the helper, the compare and call written in each arm, the second arm with a local of its own (or either arm's
  declared in its own block) and the table index written inside the subscript: 0.

Failed (scores): the same per-arm code sharing one local (70); a local per arm with the index still staged in a shared
local (55); entry pointer picked in the arms and read after the join (250); ternary pick (70); swapped compare
operands (75); global declared `volatile`, unsigned or an array (70).

Library rule: `arm_own_local_compare_call` (decomp-repair #5226). The `-mfp32` profile was the brief's compiler check,
applied from an exact `compiler_experiments` trial. The causes above are one function's measurements.
