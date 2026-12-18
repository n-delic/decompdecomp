---
title: IDO 7.1 u8 bare truthiness, un-nested calls, and stepped constant call argument
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-17
families: [ido_u8_truth_unnest_stepped_arg]
---

## Case

`func_802ABF54` (364 instructions, N64 `aero-fighters-assaul`) compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best scored **149** with two distinct mismatches:
1. **Frame size `-0xC8` vs target `-0xC0`** and `sp30` at `0x38($sp)` vs target `0x30($sp)` (9 stack-offset rows). The saved best had `s32 sp70[18]; s32 sp30[14];` (splitting two 16-word `0x40`-byte matrices unevenly), five nested `func_8021E87C(func_802CE2E0(...), ...)` calls, and `if (arg1 != 0) { if (arg1 == 1) ... }` on `u8 arg1`.
2. **Final `func_8021E87C` call argument schedule** (2 operand + 4 reordered rows): target emitted `lui $a2; addiu $a1, $zero, 0x70; addiu $a2, %lo; jal func_8021E87C; move $a0, $v0`, whereas the saved best emitted `lui $a2; addiu $a2, %lo; move $a0, $v0; jal func_8021E87C; addiu $a1, $zero, 0x70`.

## Root cause and source change

1. **IDO 7.1 `u8` parameter CSE spill (`if (arg1 != 0)` -> `if (arg1)`):** When a `u8` parameter is compared twice (`if (arg1 != 0) { if (arg1 == 1) ... }`), `if (arg1 != 0)` promotes `u8` to `s32` in both checks and causes `uopt` to reserve a 4-byte CSE stack temp slot (inflating the frame by 8 bytes and shifting local arrays upward by 4-8 bytes). Writing bare truthiness `if (arg1)` avoids the CSE slot while still emitting `lbu $v0, 0xC7($sp); beqz $v0; ...; bne $v0, $at`. (Confirmed by controlled minimal repro: `if (arg1 != 0) { if (arg1 == 1) ... }` -> `-0xC8`, `if (arg1) { if (arg1 == 1) ... }` -> `-0xC0`.)
2. **Nested call-in-call temp:** Each nested `func_8021E87C(func_802CE2E0(...), ...)` allocates an 8-byte compiler temp slot at the bottom of the frame. Un-nesting all five calls into `temp_a0 = func_802CE2E0(...); func_8021E87C(temp_a0, ...);` removes the compiler temp slot.
3. **Matrix array sizes & top-down declaration order:** Sizing both matrices to `[16]` (`sp70[16]`, `sp30[16]`) and declaring `spB8[2]` above the two 4-byte scalars (`temp_a0`, `y`) and the two matrices below them places `spB8` at `0xB8`, `sp70` at `0x70`, and `sp30` at `0x30` in a `-0xC0` frame (**149 -> 140**).
4. **Stepped constant call argument (`y = 0x7D; ... y -= 0xD;`):** Replacing the unused `f32 k_16p0 = 16.0f;` slot with `s32 y;`, setting `y = 0x7D;` before the first `func_802CE2E0`/`func_8021E87C` pair in the `else` arm, and stepping `y -= 0xD;` between the second `temp_a0 = func_802CE2E0(...)` and `func_8021E87C(temp_a0, y, &D_803264CC)` causes IDO `ugen`/`as1` to schedule `addiu $a1, $zero, 0x70` between `lui $a2`/`addiu $a2, %lo` and place `move $a0, $v0` in the `jal` delay slot (**140 -> 0**, byte-identical).

## Measured results

- Saved best -> steps 1-3 (`if (arg1)` + un-nested calls + `spB8[2]; temp_a0; k_16p0; sp70[16]; sp30[16]`): **149 -> 140** (`fast_judge` and live `compile_and_diff`).
- Steps 1-4 (`y = 0x7D; ... y -= 0xD;` replacing `k_16p0`): **140 -> 0** (`fast_judge` and live `compile_and_diff`, 364/364 instructions byte-identical).
- Rust-only `decomp-repair` family `ido_u8_truth_unnest_stepped_arg` reaches **149 -> 0** in one step from the saved best.

## Failed experiments

- Un-nesting calls alone without `if (arg1)` left the `u8` CSE slot in place (score 149 / 291 / 284).
- `switch (arg1)` or `if (arg1 != 0U)` or `if (arg1 != (u8)0)` still emitted the 4-byte `u8` CSE slot (`-0xC8`).
- `do { func_8021E87C(temp_a0, 0x70, &D_803264CC); } while (0);` moved `move $a0, $v0` between `lui $a2`/`addiu $a2` (score 120) but kept `addiu $a1, $zero, 0x70` in the delay slot; only stepping `y -= 0xD;` immediately before the call put `addiu $a1, $zero, 0x70` before `addiu $a2` and `move $a0, $v0` in the delay slot.
