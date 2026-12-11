---
title: IDO 5.3 vs 7.1 u8 parameter masking in a branch delay slot
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-11
---

## Symptom

A 35-instruction N64 function in a project defaulting to `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` stalled at score 20 across 126 attempts (including 78 automatic repair trials and 47 hand patches).

The target prologue stores `$a1` to its home slot (`sw $a1, 0x24($sp)`), loads a byte field into `$t7` (`lbu $t7, off($a0)`), tests it against `0xFF`, and masks `$a1` into `$t6` in the branch delay slot:

```asm
sw    $a1, 0x24($sp)
lbu   $t7, off($a0)
addiu $at, $zero, 0xFF
or    $a3, $a0, $zero
beq   $t7, $at, .Lexit
andi  $t6, $a1, 0xFF
beqz  $t6, .Lelse
```

Under `ido-7.1`:
- Writing the natural signature `(u8 *arg0, u8 arg1)` with `if (arg0[off] != 0xFF) { if (arg1 != 0) ... else ... }` emits `andi $a1, $a1, 0xFF` eagerly in-place before the `beq` (allocating `lbu` to `$t6` and a later constant to `$t7` instead of `$t8`), scoring **420**.
- Working around that under `ido-7.1` with `s32 arg1`, `int *__repair_home1 = &arg1;`, `u8 temp = arg0[off];`, and `if ((*__repair_home1) & 0xFF)` recovers the `sw $a1, 0x24($sp)` and the delay-slot `andi`, but allocates `lbu` to `$v0` and `andi` to `$t7` instead of `$t7` and `$t6`, stalling at **score 20** (4 register-only diffs) with no source shape under `ido-7.1` able to flip `$t6`/`$t7`.

Under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, `u8 arg1` keeps the `sw $a1, 0x24($sp)` home store, delays `andi $t6, $a1, 0xFF` into the `beq` delay slot, allocates `lbu` to `$t7`, and allocates the later immediate to `$t8`.

## Source change and measured result

- Baseline (`ido-7.1`, `s32 arg1` + `int *__repair_home1 = &arg1;` + `u8 temp`): **score 20** (app judge and `fast_judge.py`).
- Natural C (`(u8 *arg0, u8 arg1)`, no `__repair_home1`, no `u8 temp`, `if (arg1 != 0) { ... } else { ... }`) under `ido-7.1`: **score 420** (`fast_judge.py`).
- Same natural C under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`: **score 0, byte-identical** (`fast_judge.py` and app `suggest` match).

## Failed experiments that would otherwise be repeated

Under `ido-7.1`, none of the following moved past score 20:
- Declaring a `u8 flag = (u8)arg1;` or `u8 flag = arg1 & 0xFF;` local before or after `temp` (30 to 220).
- Removing `u8 temp` while keeping `__repair_home1` (30).
- Swapping declaration order of `__repair_home1` and `temp`, or rewriting `((*__repair_home1) & 0xFF) != 0` (20).
- Running `home_pointer_narrow`, `mask_to_narrow`, `local_weight_ladder`, `temporary_hoist`, or `parameter_carriers` under `ido-7.1` (worse or identical, because narrowing `arg1` to `u8` regresses 20 -> 420 under `ido-7.1`).

## Evidence scope

- Controlled comparison on the same natural C source between `ido-7.1` (score 420) and `ido-5.3` (score 0) with identical flags (`-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, minus `-woff`), corroborated by matched 70%-similar neighbours in the same ROM whose `ido-5.3` prologues exhibit the identical `sw $a1` / `lbu $t7` / `beq $t7, $at` / `andi $t6, $a1, 0xFF` / `beqz $t6` sequence.
- Takeaway: when an `ido-7.1` near-match uses `__repair_home1` on a masked `s32` parameter and stalls on `$v0`/`$t7` vs `$t7`/`$t6` register diffs, check whether the target's `andi $t6, $a1, 0xFF` in a branch delay slot is an `ido-5.3` `u8` parameter prologue before trying further `ido-7.1` declaration/temporary shuffles.
