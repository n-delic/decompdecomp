---
title: A scheduler thread loop as while (1), interleaved reloads as volatile globals, and a held float arm (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: float_arm_compound_held_flip, reloaded_extern_volatile, copy_store_between_loads_extern_volatile, call_slot_extern_volatile_store, m2c_switch_loop
---

What the function (or case) looked like and the exact compiler and flags:

A 139-instruction N64 scheduler thread, the SDK sample's `__scMain` shape: `while (1) { osRecvMesg(&sc->interruptQ, &msg, 1);
switch (msg) { ... } }` with five cases (retrace, RSP done, RDP done, pre-NMI, a task-list case), KMC GCC 2.7.2 `-G0 -mips3
-mgp32 -mfp32 -O2`. m2c's draft (2824) wrote the loop as a `loop_1:` label with a `goto loop_1;` in every case and let the
switch's out-of-range values fall into the pre-NMI tail. The target hoists the jump-table base into `$s3` and `-1` into `$s2` in
the prologue, which only a real loop gives.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's standalone judge (fast_judge.py), confirmed by the app's compile_and_diff (0, linked bytes identical).
1. `while (1)` with a `switch` whose cases `break`, the pre-NMI tail inside its own case, a `u64` global for the high-word load
   that is never used (`lw $a2, G; lw $a3, G+4; subu $v1, $v1, $a3`: `osGetTime() - G` truncated to 32 bits), and the callees'
   stray m2c arguments dropped: 2824 -> 1565. The structure alone, draft spelling otherwise kept: 2209; with the u64 global 2144;
   with the tail moved into its case 2034.
2. Two globals the target loads twice each, interleaved (`lw A; lw B; lw A; lw B` before four record stores), declared
   `volatile`: 1565 -> 1160 (A alone 1400, B alone 1820).
3. `if (tv == 0) { G += 0.02f; } else { G += 1/60.f; }` as `f32 t = G; if (tv != 0) { G = t + 1/60.f; } else { G = t + 0.02f; }`:
   1160 -> 535 (the held local with the original test 790; the test turned without the local 1160). The target loads G and the
   first constant before a `beql` whose slot holds the add.
4. `gReady = A;` where the target keeps the store between A's load and the next global's load: `gReady` declared `volatile`
   535 -> 120; then the global stored just before the RDP-done call (`lui $at; jal; sw` in the slot) `volatile` too: 0.

Failed experiments that would otherwise be repeated:

- The float step as a conditional expression (`G += c ? A : B;`, `G = G + (c ? A : B)`): 1150, the compiler still branches
  before loading G. An increment local set to the first constant and overridden: 1645.
- Declaring the stored global of step 4 volatile with the pointer-fence family's scaffold already in place (the library's best
  child from 535, `global_store_pointer_fence`, 255): 210, a dead end at 135.

What is controlled evidence and what is one function:

One function. decomp-repair #4367 adds `copy_store_between_loads_extern_volatile` and `float_arm_compound_held_flip` and widens
`reloaded_extern_volatile` to interleaved loads; with them `prove_chain --families all --max-judged 0` goes from the hand
rewrite at 1565 to 0 in four steps (without them it stalls at 1405). Step 1 is on the repair list (`m2c_switch_loop` declines
a label with more than one `goto`). Why the test's polarity matters in step 3, and the sched.c reason for step 4 (volatile
references depend on each other), are hypotheses, not read from the compiler source.
