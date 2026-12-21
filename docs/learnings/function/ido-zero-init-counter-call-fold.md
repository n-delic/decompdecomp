---
title: IDO 7.1 -O2 constant-propagates only the first stepped-counter call after zero-init
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- `func_802FBC84` (polished as `initFighterSelectSlots`, 106 instructions, N64, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
- After calling `getMenuCursorIndex()` and two `getCraftSideExtraFlag(...)` calls, the function invokes `initObjSlotFromTables(arg0, var_s1, var_s2)` four times in sequence, then conditionally twice more, then a 12-entry `switch` (`D_803448C0`) and a final loop.
- In the target assembly, the first call passes `(arg0, 0, 0)`, followed by `addiu $s1, $zero, 1; addiu $s2, $zero, 1`, and the next three calls pass `($s4, $s1, $s2)` with `addiu $s1, $s1, 1; addiu $s2, $s2, 1` after each call.
- Because the saved best (score 634) wrote `initObjSlotFromTables(arg0, 0, 0); var_s1 = 1; var_s2 = 1;`, IDO 7.1 `-O2` (uopt) constant-propagated `var_s1 = 1; var_s2 = 1` into the *second* call (`1, 1` -> `addiu $s1, $zero, 2; addiu $s2, $zero, 2`), dropping two `move` instructions (8 bytes) and shifting all 12 jump-table entries in `D_803448C0` by 8 bytes.

The source change, and the measured result before and after (scores, the judge used):

- Folded `initObjSlotFromTables(arg0, 0, 0); var_s1 = 1; var_s2 = 1;` into:
  ```c
  var_s1 = 0;
  var_s2 = 0;
  initObjSlotFromTables(arg0, var_s1, var_s2);
  var_s1++;
  var_s2++;
  ```
  - Exact judge (`fast_judge.py` and app `compile_and_diff`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`): **634 -> 4** (all instruction, register, operand, and `.rodata` jump-table mismatches resolved; only the 4 stack-offset rows from `s32 pad[4]` vs `s32 pad[2]` remained).
- Resized `s32 pad[4]` to `s32 pad[2]` (stack frame `0x50` -> `0x48`): **4 -> 0 (byte-identical)**, verified in the app (`revision=45b9a39d7e58b00f51d0`).
- Automated in `RetroReversing/decomp-repair` as Rust-only family `zero_init_counter_call_fold` (PR #3833); running `decomprepair propose --only zero_init_counter_call_fold` on the saved best reproduced **634 -> 4** in one step (and `unused_frame_padding_shrink` closes 4 -> 0).

Failed experiments that would otherwise be repeated:

- Rewriting the four calls as `for (var_s0 = 0; var_s0 < 4; var_s0++) { initObjSlotFromTables(arg0, var_s1, var_s2); var_s1++; var_s2++; }`: IDO 7.1 `-O2` does not unroll a 4-iteration loop containing a function call (score 2741).

What is controlled evidence and what is one function:

- One-function observation (`func_802FBC84` / `initFighterSelectSlots`) with exact-judge verification of both the isolated `zero_init_counter_call_fold` step (634 -> 4) and the combined match (634 -> 0).
- Hypothesis (not confirmed in IDO source): IDO's uopt propagates constant initialisers across a single call boundary and folds the immediately following `++` into a constant load, but stops constant-propagating after that folded update.
