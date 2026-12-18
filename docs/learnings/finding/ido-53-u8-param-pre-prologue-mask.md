---
title: IDO 5.3 vs 7.1 u8 parameter masking before stack-frame setup and home store
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-18
---

## Symptom

A 29-instruction non-leaf N64 function in a project defaulting to `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` stalled at score 213 across 91 attempts.

The function takes `(Struct12 *arg0, u8 arg1, f32 arg2)` and indexes `arg0[arg1]` before calling two functions (spilling `arg1` to its `u8` parameter home byte `0x27($sp)` across the first call). The target prologue masks `$a1` into `$t6` *before* `addiu $sp, $sp, -0x20` and `sw $a1, 0x24($sp)`:

```asm
andi  $t6, $a1, 0xff
sll   $t7, $t6, 2
addiu $sp, $sp, -0x20
subu  $t7, $t7, $t6
sll   $t7, $t7, 2
sw    $ra, 0x14($sp)
sw    $a1, 0x24($sp)
addu  $v0, $a0, $t7
lbu   $t8, ($v0)
```

Under `ido-7.1` with the same flags, natural C (`arg0[arg1].field`) produces every instruction, stack frame (`-0x20`), home store (`sw $a1, 0x24($sp)`), byte spill (`sb ..., 0x27($sp)` / `lbu $a0, 0x27($sp)`), and pointer spill (`sw $v0, 0x1c($sp)`) identically, EXCEPT that `ido-7.1` masks `$a1` in place (`andi $a1, $a1, 0xff`). Because overwriting `$a1` creates a WAR dependency against `sw $a1, 0x24($sp)`, `ido-7.1` cannot schedule `andi` ahead of the prologue and shifts every subsequent temp register down by one (`$a1/$t6/$t7/$t8` instead of `$t6/$t7/$t8/$t9`), scoring **320**:

```asm
addiu $sp, $sp, -0x20
sw    $a1, 0x24($sp)
andi  $a1, $a1, 0xff
sll   $t6, $a1, 2
subu  $t6, $t6, $a1
sll   $t6, $t6, 2
sw    $ra, 0x14($sp)
addu  $v0, $a0, $t6
lbu   $t7, ($v0)
```

Under `ido-5.3` with the identical flags, the exact same C masks `$a1` into `$t6` (`andi $t6, $a1, 0xff`), schedules `andi` and `sll` ahead of `addiu $sp` and `sw $a1`, and allocates `$t6/$t7/$t8/$t9` identically to the target (**score 0**).

## Source change and measured result

1. Starting `best.c` (`ido-7.1`, m2c raw-offset form with hallucinated `f32` first argument `func_80207130(arg2, 0)` where target only zeroes `$a0`, plus `u8 temp_t6` / `void *sp1C` / `arg1 = temp_t6`): **score 213**.
2. Dropping the spurious `arg2` argument to `func_80207130(0)` (matching target `or $a0, $zero, $zero` and matched neighbour) while keeping the m2c locals under `ido-7.1`: **score 208** (still frame `0x28` and extra `andi $a3, $a1, 0xff`).
3. Rewriting to natural direct struct-array indexing `arg0[arg1].unk0` with `u8 arg1` and `func_80207130(0)` (no local pointer or byte temp):
   - Under `ido-7.1`: **score 320** (exact instructions and stack slots, but `sw $a1, 0x24($sp)` + in-place `andi $a1, $a1, 0xff` and `$t6..$t9` shifted down by 1).
   - Under `ido-5.3` (same flags): **score 0, byte-identical** (`fast_judge.py` and app `suggest` match).

## Failed experiments that would otherwise be repeated

Under `ido-7.1`, none of the following moved the `andi $a1, $a1, 0xff` into `$t6` while keeping the `0x20` frame and `0x1c($sp)` / `0x27($sp)` spill layout:
- Local pointer `Struct12 *entry = &arg0[arg1];` (score 322, shifts pointer spill from `0x1c($sp)` to `0x18($sp)`).
- Local `u8 idx = arg1;` (score 322, same in-place `andi $a1, $a1, 0xff`).
- Changing callee prototype `void func_8022C254(u8)` vs `void func_8022C254(s32)` (score 320, identical).
- Explicit `arg0[arg1 & 0xFF]` (score 772, emits both `andi $a1, $a1, 0xff` and `andi $t6, $a1, 0xff` and spills `sw $a1, 0x1c($sp)`).
- `(s32)arg1` cast in the subscript or `s32 arg1` parameter with `(u8)arg1` (scores 717–752, replaces `sb/lbu 0x27($sp)` with word `sw/lw`).

## Evidence scope

- Controlled comparison on the exact same 17-line C source between `ido-7.1` (score 320) and `ido-5.3` (score 0) with identical flags (`-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
- Takeaway: when an `ido-7.1` candidate matches every instruction and stack offset of a `u8`-parameter function except that `ido-7.1` emits `addiu $sp; sw $a1, 0x24($sp); andi $a1, $a1, 0xff` while the target schedules `andi $t6, $a1, 0xff` before `addiu $sp` and `sw $a1, 0x24($sp)` (shifting all `$t6..$t9` by one), test `ido-5.3` with the same flags before trying further `u8` local/cast workarounds.
