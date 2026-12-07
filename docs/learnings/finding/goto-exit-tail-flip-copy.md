---
title: goto exit tail flip copy
kind: finding
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2
evidence: observation
date: 2026-12-03
---

A 5,800-instruction N64 menu handler (a `void` function built as one chain of per-screen handlers), SN GCC 2.8.1,
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. A save-dialog tail `block_427:` was reached by `goto` from
three arms: `if (func_80013880() == 0) { D_800728C4 = 1; sel = x; return; } D_800728C4 = 0; loadSaveBlockFromPak(); return;`.

Source change and result (the app's exact judge, one function): the shared tail written as one copy per site, each copy
with its leading test inverted (`if (func_80013880() != 0) { D_800728C4 = 0; loadSaveBlockFromPak(); return; }
D_800728C4 = 1; sel = x; return;`): 1365 -> 1270. The family is decomp-repair `goto_exit_tail_flip_copy`
(`prove_chain.py --families goto_exit_tail_flip_copy` reached 1270 from the shared form in one step).

Failed experiments: `goto_exit_tail_copy` alone (the three copies in the original order, no flip) stayed at 1365
(none of its 3 children improved). The flip needs the per-site copies; neither edit gains alone. Hypothesis, not
confirmed in the compiler source: with the arms swapped each copy's delay slots and jump to the epilogue change, and
cross-jumping then merges the tails differently.

Evidence level: one function, measured with the exact judge; no controlled regression test beyond the Rust unit tests.
