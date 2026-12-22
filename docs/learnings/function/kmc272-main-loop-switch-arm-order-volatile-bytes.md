---
title: A main-thread message loop: switch arms in block order, a sign-extended byte read is volatile, volatile byte stores keep their order
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 329-instruction N64 main-thread function, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`: it starts four threads, waits
for a 0xABE message, then loops forever on `osRecvMesg` and dispatches on `*(s16 *) msg` with a compare tree
(`beq 2; slti 3; beql ..., li 4; beq 1; j loop` / `beq 4; beq 0xABE; j loop`, no jump table). One arm ends in `for (;;) {}`,
so the function has a dead epilogue. The saved best was m2c's draft with a broken loop (6710).

The source change, and the measured result before and after (scores, the judge used):

All scores from `fast_judge.py` (the app's judge-worker), the last confirmed by the app's `compile_and_diff` (0).
1. A typed rewrite from the target, cases written 1, 2, 4, 0xABE: 3660.
2. The cases in the order of their blocks in the target, 4, 1, 0xABE, 2 (GCC emits case bodies in source order): 1190 alone.
3. A byte global the target reads `lbu; sll 24; sra 24` (a `(s8) G` table index) declared `extern volatile u8 G;`: with a
   plain `u8` (or `s8`) every spelling gives one `lb`; combine never folds a volatile load into the extension. 3660 -> 3040
   alone, with 2: 450.
4. Two more byte globals `volatile u8`: one stored just before that volatile byte's load (the target keeps the store first),
   one stored before an `osSendMesg` whose argument setup the target keeps ahead of it (the store lands in the `jal`'s slot).
   Each alone 180 or 270, together 0. `extern_volatile_global` finds both from 450 (prove_chain; its default 400-variant cap
   stopped after the first).
5. Also needed and true to the target: `x++` on a volatile `s32` reloads after its store (`lw; addiu; sw; lw`), a difference stored to a
   `volatile u32` then read twice converts through `cvt.d.w` plus `bltzl ... add.d` (2^32 kept in an
   FPU saved register for the loop), and `D = osGetTime() - frameStartTime;` loads both halves of the `u64`.

Failed experiments that would otherwise be repeated:

- None of decomp-repair's switch-order modules (switch_case_order_repairs, compare_tree_arm_order,
  reorder_shared_label_cases, switch_tail_arm_order) propose anything for step 2 (repair list 1797975668-da74).
- `byte_extern_sign_extend_volatile` took only arrays (decomp-repair #4670 adds scalars), and even then it sees no site
  because the families' listing spells the global `%lo(D_80022B20 + 0x204)` (repair list 1797975668-0599).

What is controlled evidence and what is one function:

Steps 3 and 4 are controlled (one declaration changed each, scores measured both ways). Step 2 is one function.
