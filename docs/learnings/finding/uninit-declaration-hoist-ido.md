---
title: Hoisting an uninitialized local declaration ahead of an initialized pointer shifts IDO 7.1 spill slots
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

- Project `aero-fighters-assaul`, `func_80201C00` (56 instructions), compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best (score 2) had only 2 stack-offset mismatch rows: `idx` spilled across `fault_assert` at `0x18($sp)` instead of the target's `0x1c($sp)`.
- The leading declarations were mixed initialized and uninitialized:
  ```c
  u8 *home = &arg0;
  s32 idx;
  s32 n = gNumEmitters;/*__repair_loop_weight*/do {
  idx = *home;} while (0);
  ```
- Existing declaration-order families (`declaration_front`, `byte_spill_declaration_order`, `ido_sp_declaration_order`) stop scanning the leading declaration block at the first line containing `=`, so none of them emitted any candidate.

The source change, and the measured result before and after (scores, the judge used):

- Swapping the declaration order so the uninitialized `s32 idx;` precedes the initialized `u8 *home = &arg0;` (preserving evaluation order and semantics):
  ```c
  s32 idx;
  u8 *home = &arg0;
  ```
- Measured with `fast_judge.py` and confirmed via `compile_and_diff` (`setup.py try`): score `2 -> 0` (byte-identical, 56 instructions).
- Automated in `decomp-repair` as the Rust-only family `uninit_declaration_hoist`, which scans leading mixed declaration blocks and proposes hoisting uninitialized local declarations ahead of earlier initialized declarations.

Failed experiments that would otherwise be repeated:

- Inlining `u8 *home = &arg0;` into `*(u8 *)((char *)&arg0)` while keeping `s32 n = gNumEmitters;` and the `do { ... } while (0);` wrapper: score `110` (regressed).
- Inlining `home` and dropping the `do { ... } while (0);` wrapper: score `45`.
- Matching the sibling `func_80201B0C` shape (`do { idx = *(u8 *)((char *)&arg0); if (idx >= gNumEmitters) ... } while (0);` without `s32 n`): score `60`.

What is controlled evidence and what is one function:

- Controlled observation on one IDO 7.1 `-O2` function (`func_80201C00`): a single declaration swap (`u8 *home = &arg0; s32 idx;` -> `s32 idx; u8 *home = &arg0;`) shifted the spill slot from `0x18($sp)` to `0x1c($sp)` with no other code changes.
- Note: the matched candidate retains the saved best's `/*__repair_loop_weight*/do { idx = *home;} while (0);` scaffolding.
