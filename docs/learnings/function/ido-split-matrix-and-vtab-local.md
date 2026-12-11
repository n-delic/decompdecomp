---
title: IDO 7.1 split 4x4 stack matrix, scalar frame slots, and vtable local register order
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

## Case

A 65-instruction N64 function in an N64 flight-action game (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) stalled at score 9 with all instructions matching except the frame size (`-0x70` vs target `-0x68`).

The saved best declared a split 4x4 matrix (`f32 sp58[3]; f32 sp28[12];`) below three redundant m2c scalar/pointer temporaries (`s32 var_t0; void *temp_v0; void *temp_v1;`) plus a fourth pointer temporary (`u8 *temp_v1_2;`), and performed a C++-style virtual call through `*(u8 **)(arg0 + 0xC)` and its vtable at `+0xD8`.

## Source change and measured results

Measured with the app's exact judge (`fast_judge.py` and `compile_and_diff`):

1. **Merge split matrix into 1D `f32 sp28[16]`** (`sp58[0..2]` -> `sp28[12..14]`), keeping `math_mtx4Identity(sp28)` type-valid for `void math_mtx4Identity(f32 *)`: score 9 -> 16 (frame grew `0x70 -> 0x78`, `sp28` at `0x2C`, 12 bytes below top of frame due to the 3 leading scalar declarations).
2. **Declare `f32 sp28[16]` first and inline the 4 redundant m2c temporaries**: score 16 -> 27; frame shrank by `0x10` to exact `-0x68` and `sp28` landed at exact `0x28` (`0x58..0x60` for `sp28[12..14]`), leaving only the `$t0` spill offset (`0x20` vs `0x1C`) and a `$v0`/`$v1` swap in the vtable call.
3. **Keep one local `u8 *vtab;` holding the vtable pointer** (`*(u8 **)(*(u8 **)(arg0 + 0xC) + 0xD8)`): score 27 -> 5. The single 4-byte local below `sp28[16]` shifted the `$t0` spill from `0x20` to exact `0x1C` (0 stack diffs), and making the vtable pointer a user local gave it `$v0` while the CSE'd `this` pointer `*(u8 **)(arg0 + 0xC)` took `$v1` (fixing all 4 register rows before the `jalr`).
4. **Order the `this`-adjust addition as `ptr + delta`** (`*(u8 **)(arg0 + 0xC) + *(s16 *)(vtab + 0xA8)` instead of `delta + ptr`): score 5 -> 0 (byte-identical, confirmed in app).

## Failed experiments

- Keeping `f32 sp58[3]` and `f32 sp28[12]` split while moving them above the scalars: score 14 (frame stayed `0x70`, `sp28` shifted to `0x34`).
- Keeping two pointer locals (`void *temp_v1; u8 *temp_v1_2;`) below `f32 sp28[16]`: score 41 (frame grew back to `0x70` because IDO reserves 4 bytes per declared local even when register-allocated).
- Keeping `u8 *temp_v1_2;` (for `this`) instead of `u8 *vtab;` (for the vtable): score 25 (0 stack diffs, but `this` took `$v0` and the vtable CSE took `$v1`).
- Casting both sides of the `this`-adjust add to `s32`: score 5 (`addu $a0, $v1, $t8` remained swapped).

## Evidence level

Single-function observation on IDO 7.1 `-O2 -mips2`. The repair gaps found in `ido_stack_matrix_merge` (pointer locals stopping declaration scanning, 1D `f32[16]` merge for `f32 *` callees, and sinking leading non-`spXX` scalars below `spXX`) are covered by unit tests in `RetroReversing/decomp-repair` PR #2889.
