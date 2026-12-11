---
title: IDO 7.1 scaled-index and address locals must be inlined together to shrink an 8-byte frame excess
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

### What the function looked like and the exact compiler and flags

A 54-instruction N64 function built with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` was stuck at score 7. Every instruction matched except the stack frame size (`addiu $sp, $sp, -0x28/+0x28` vs target `-0x20/+0x20`) and the resulting +8 shift on the caller-home `$a0`/`$a3` and 5th-argument `arg4` stack offsets (`0x28($sp)`/`0x38($sp)` vs `0x20($sp)`/`0x30($sp)`).

The m2c draft declared two single-assignment locals:
- `s32 temp_t0;` assigned `temp_t0 = arg1 * 0xC;` (a scaled struct-array index), and
- `f32 *temp_a2;` assigned `temp_a2 = arg0 + 0x2C;` (a field address).

Hypothesis (unconfirmed in IDO source, which is proprietary): IDO 7.1 reserves a 4-byte local frame slot for each declared user local even when the optimiser keeps it in a register or CSE-spills it to separate spill slots (`0x18($sp)` and `0x1C($sp)`), and rounds the total frame up to an 8-byte boundary. Removing only one of the two 4-byte locals still leaves 4 bytes of local-variable space, which rounds up to the same 8-byte increment (`0x28`), so single-variable inlining never shrinks the frame.

### The source change, and the measured result before and after

Inlining both `temp_t0` as `(arg1 * 0xC)` and `temp_a2` as `(arg0 + 0x2C)` and deleting both declarations reduced the score from **7 → 0** (byte-identical) in both `fast_judge` and the app's `compile_and_diff`.

Extended `decomp-repair` family `frame_copy_local_fold` (`RetroReversing/decomp-repair#2883`) so `address_form` recognizes `base * CONST` and `base << CONST` alongside `base + CONST`, `base - CONST`, and `&SYMBOL`. Running `decomprepair run frame_copy_local_fold` on the saved score-7 draft emits 3 children, with child 0 scoring **0** directly in `fast_judge`.

### Failed experiments that would otherwise be repeated

- Inlining only `temp_a2` (address local alone) left `temp_t0` in the frame and scored **11** (or **7** in earlier trials).
- Inlining only `temp_t0` (scaled-index local alone) left `temp_a2` in the frame and scored **11** (or **466** when `M2C_FIELD` rewrote expressions differently).
- Moving `temp_a2` into a nested `if` block scope did not shrink the frame (remained **7**).
- Replacing `if (temp_t0 == 0xC)` with `if (arg1 == 1)` while keeping `temp_t0` declared remained **7**.

### What is controlled evidence and what is one function

- One function (54 instructions, IDO 7.1 `-O2 -mips2 -G 0`), controlled by comparing single-local removal (11 / 11) against simultaneous removal of both locals (0) on the exact same saved draft in `fast_judge` and `compile_and_diff`.
