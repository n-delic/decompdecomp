---
title: IDO 7.1 big-endian byte home pointer scaffolding on an s32 parameter vs native u8 parameter
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

## Symptom

A 54-instruction N64 audio function (`func_80203654`, `aero-fighters-assaul`) stalled at score 50 (10 register-only diffs) across 8+ agent sessions.

The target prologue masks `$a0` into `$a2`, homes `$a0` to `0x18($sp)`, branches on `$a2 < 0x10`, stores `$a2` to the big-endian low byte `0x1B($sp)` in a `jal` delay slot, and reloads `lbu $a2, 0x1B($sp)` after the call:

```asm
andi       $a2, $a0, 0xFF
addiu      $sp, $sp, -0x18
slti       $at, $a2, 0x10
sw         $ra, 0x14($sp)
sw         $a0, 0x18($sp)
beqz       $at, .L80203710
or         $a1, $a2, $zero
lui        $a0, %hi(sDebugStoppingVoiceFmt)
addiu      $a0, $a0, %lo(sDebugStoppingVoiceFmt)
jal        func_802011D0
sb         $a2, 0x1B($sp)
lbu        $a2, 0x1B($sp)
```

The saved best at score 50 tried to reproduce the `0x1B($sp)` byte spill manually on an `s32` parameter using a big-endian offset pointer and a masked local:

```c
void func_80203654(s32 arg0)
{
  s32 temp_a2;
  u8 *p;
  p = (u8 *) &arg0 + 3;
  temp_a2 = arg0 & 0xFF;
  if (temp_a2 < 0x10)
  {
    do { *p = temp_a2; func_802011D0(sDebugStoppingVoiceFmt, temp_a2); } while (0);
    func_80234E90(gSfxPlayer, gSfxSndHandles[*p]);
```

Because `temp_a2` is a separate `s32` local and `&arg0` is taken, IDO 7.1 allocates `temp_a2` to `$v0` instead of `$a2`.

In reality, that exact `andi $a2, $a0, 0xFF` / `sw $a0, 0x18($sp)` / `sb $a2, 0x1B($sp)` / `lbu $a2, 0x1B($sp)` sequence is what IDO emits natively for a `u8 arg0` parameter spilled across a call.

## Source change and measured result

- Baseline (`s32 arg0`, `u8 *p; p = (u8 *)&arg0 + 3;`, `temp_a2 = arg0 & 0xFF;`, `*p = temp_a2;`): **score 50** (`fast_judge.py` and app judge).
- Narrowing `s32 arg0` to `u8 arg0` and dropping `p` / `*p = temp_a2;` **without** inlining `temp_a2 = arg0 & 0xFF;`: **score 270** (regresses, because the redundant `& 0xFF` local still perturbs allocation).
- Narrowing `s32 arg0` to `u8 arg0`, dropping `p` / `*p = temp_a2;`, **and** inlining `temp_a2 = arg0 & 0xFF;` into `arg0` together (keeping or removing `do { ... } while (0);`, and with or without the second arg to the invalid-voice log call): **score 0, byte-identical** under both default `ido-7.1 -O2` and `ido-5.3 -O2`.

Automated in `decomp-repair` family `home_pointer_narrow_param` (PR #3313), which now recognizes big-endian narrow-offset home pointers (`(u8 *)&arg + 3`, `(u16 *)&arg + 1`, inline or split declaration) with redundant `*p = ...;` stores and emits the combined narrow + drop-home + inline-masked-temp child first (verified 50 -> 0 via `decomprepair propose --only home_pointer_narrow_param` + `fast_judge.py`).

## Failed experiments that would otherwise be repeated

- Keeping `s32 arg0` + `u8 *p = (u8 *)&arg0 + 3;` and reordering declarations of `p` and `temp_a2`, moving `temp_a2` inside the `if`, or using `u8 temp_a2 = arg0 & 0xFF;` (50 to 550; never moves `andi` from `$v0` to `$a2`).
- Narrowing `arg0` to `u8` and dropping `p` while leaving `temp_a2 = arg0 & 0xFF;` in place (regresses 50 -> 270, creating a valley that single-step searches cannot cross).

## Evidence scope

- Controlled minimal-edit isolation on `aero-fighters-assaul/func_80203654` under `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (verified via `fast_judge.py` and app `compile_and_diff` match).
- Takeaway: when an IDO function has `u8 *p = (u8 *)&arg + 3;` (or `u16 *p = (u16 *)&arg + 1;`) and a `temp = arg & 0xFF;` local, narrow the parameter to `u8`/`u16`, remove the home pointer, and inline the masked local **in one combined step**.
