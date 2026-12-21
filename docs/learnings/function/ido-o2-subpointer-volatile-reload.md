---
title: IDO -O2 two-offset sub-pointer split, volatile guarded reload, and non-void callee register reservation
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

A 204-instruction N64 boss/door update (`func_80322BB0` / `updateDoorAnimation` in `aero-fighters-assaul`), built with
`ido-7.1 -O2 -mips2`, saved at 435.

The saved best cached `temp_a0 = *(u8 **)(arg0 + 0x14);`, stored through `*(f32 *)(temp_a0 + 0x6D0 + 0x170) = *(f32 *)(temp_a0 + 0x32AC) - arg1;`,
and then tested `if (*(f32 *)(temp_a0 + 0x32AC) < 3600.0f)` with `func_802AFFF8(temp_a0, *(f32 *)(temp_a0 + 0x32AC) + 60.0f);`.
IDO folded `0x6D0 + 0x170` into `swc1 $f4, 0x840($a0)` instead of `addiu $v1, $a0, 0x6d0; swc1 $f18, 0x170($v1)` and CSEd the
second `0x32AC($a0)` load across the branch.

Steps from 435 to 0:
1. Move the store into a compound block with `u8 *v1 = *(u8 **)(arg0 + 0x14) + 0x6D0;` and `f32 f = *(f32 *)(*(u8 **)(arg0 + 0x14) + 0x32AC);`
   and inline `*(u8 **)(arg0 + 0x14)` into the `if` (435 -> 194, +8 bytes frame).
2. Drop the now-redundant `u8 temp[8];` padding local so the frame returns to `0xC8` (194 -> 175).
3. Inside the `if`, reload `*(volatile f32 *)(*(u8 **)(arg0 + 0x14) + 0x32AC)` (175 -> 65, 13 float/int regalloc diffs), and assign it
   back into the reused `f` local so the reload takes `$f0` and restores the round-robin float register alignment for the rest of the
   function (65 -> 10, only `$v0` vs `$v1` on `addiu $v1, $a0, 0x6d0`).
4. Change the preceding unused-result callee prototype from `void func_803096C0(f32);` to `u16 func_803096C0(f32);` (matching
   neighbouring matched functions): keeping `$v0` occupied at the call site makes IDO allocate `v1` to `$v1` (10 -> 0).

Failed experiments: nested struct view for `0x6D0 + 0x170` (459), non-block `temp_v0 = temp_a0 + 0x6D0` (640), `*(s8 **)` /
`*(void **)` / `(f32 **)` type-mismatch casts to defeat CSE on `0x32AC` (all 175), `do { ... } while (0)` wrapper (175), plain
local reload without `volatile` (175).

Controlled and one-function evidence: one function (same `0x6D0` + `0x170` sub-pointer idiom also observed in matched
neighbours `updateIdleVehicleSetup` and `updateDistanceFade`).

Automation: Rust-only `decomp-repair` family `ido_subptr_volatile_reload` (`RetroReversing/decomp-repair#3783`) reproduces
435 -> 0 in one step from the pre-match saved best (4 children scored 0, 15, 10, 25).
