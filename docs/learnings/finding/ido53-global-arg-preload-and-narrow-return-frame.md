---
title: IDO 5.3 narrow-return nested-call frame bloat, chained float-store temp, and zero-stack `$v0` global preload
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-21
families: [ido_global_arg_preload_guard]
---

## Case

`func_802A9B84` (renamed `initGameplayState`, 251 instructions, N64) in `aero-fighters-assaul`.

The function's default profile was `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (saved best score **359**), while the target emits IDO 5.3's `andi $t2, $a1, 0xffff; jal func_80318E14; move $a1, $t2` instead of IDO 7.1's folded delay-slot `andi $a1, $a1, 0xffff`. Under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, the saved C scored **82** with a `0x58` frame (target `0x38`), `move $v1, $v0` ordered before `sw $v0, 0x65fc($s0)`, and `D_80348B9B` loaded into `$a1` instead of `$v0`.

## Findings (hypotheses, unconfirmed in proprietary IDO source)

1. **Store-before-copy on null-init pointer (`82 -> 22`):**
   Writing `*(void **)(arg0 + 0x65FC) = func_802A8C48(arg0); t = *(void **)(arg0 + 0x65FC);` instead of `t = func_802A8C48(arg0); *(void **)(arg0 + 0x65FC) = t;` emitted `sw $v0, 0x65fc($s0); move $v1, $v0`, eliminating the only ordering diff.
2. **Chained float-call store reserves an extra 8-byte temp (`-0x40 -> -0x38`):**
   `*(f32 *)(arg0 + 0x32A8) = *(f32 *)(arg0 + 0x32B0) = func_80222E50();` added 8 bytes to the IDO 5.3 frame compared to store-and-reread:
   ```c
   *(f32 *)(arg0 + 0x32B0) = func_80222E50();
   *(f32 *)(arg0 + 0x32A8) = *(f32 *)(arg0 + 0x32B0);
   ```
3. **Wrong narrow return prototype (`u8` vs `s32`) on a nested call argument inflates the frame by 8 bytes:**
   In `func_802E4E24(..., func_802FC87C(arg0 + 0x340C, 1), 1)`, declaring `u8 func_802FC87C(void *, s32);` instead of its matched `s32` return type reserved an extra stack slot in IDO 5.3, pushing a 2-local (`8`-byte) function from `-0x38` to `-0x40`. Changing the prototype to `s32 func_802FC87C(void *, s32);` (along with dropping redundant locals `sp24`, `sp20`, `t`, `r`, `f`, `six`, `temp`, keeping only `u8 *arg0; arg0 = arg0_in;` and `s32 sp30;`) matched the `0x38` frame and every stack offset (`0x18`, `0x1c`, `0x20`, `0x24`, `0x28`, `0x30`), leaving score **15** (only the 3 instructions of `D_80348B9B` in `$a1` vs `$v0`).
4. **Zero-stack `$v0` preload for a narrow global call argument (`15 -> 0`):**
   With 3 CSE spills (`0x20`, `0x24`, `0x28`), IDO 5.3's `-0x38` frame fits at most 8 bytes of locals (`0x30..0x37`); adding even a 1-byte `u8 v = D_80348B9B;` or comma temporary `(0, D_80348B9B)` moved the load from `$a1` to `$v0` but grew the frame to `-0x40` (score **46**). Guarding the call with `if (D_80348B9B || 1) func_80318E14((arg0 + 0x365C), (D_80348B9B + 1) & 0xFFFF);` pre-loaded `D_80348B9B` into `$v0` (`lui $v0; lbu $v0; lw $a0, 0x24($sp); addiu $a1, $v0, 1`) with zero extra locals or stack slots: **15 -> 0** (confirmed on both a 5-line standalone `ido-5.3 -O2 -mips2` reproducer and `func_802A9B84`).

## Source change and measured result

- Saved best (`ido-7.1`): **359**
- `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`: **82**
- Store-before-copy on `0x65FC`: **82 -> 22**
- Drop redundant locals + store-and-reread `0x32B0`/`0x32A8` + `s32 func_802FC87C`: **22 -> 15** (exact `0x38` frame and all spill offsets)
- `if (D_80348B9B || 1)` preload guard: **15 -> 0** (byte-identical, applied via `suggest` under `ido-5.3`)
- Scaffolding relied on: `u8 *arg0; arg0 = arg0_in;` (for uopt spill-slot ordering `0x20`/`0x24`/`0x28`) and `if (D_80348B9B || 1)` (for `$v0` load without a stack slot).
- Added Rust-only `decomp-repair` family `ido_global_arg_preload_guard` (`RetroReversing/decomp-repair#3750`).

## Scope

One N64 `ido-5.3 -O2 -mips2` function (`func_802A9B84` / `initGameplayState` in `aero-fighters-assaul`) plus controlled 5-line `ido-5.3` snippet verification of the `if (G || 1)` preload and 8-byte vs 9-byte local frame threshold.
