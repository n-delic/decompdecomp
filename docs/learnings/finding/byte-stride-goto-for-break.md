---
title: byte-strided goto loop vs element-indexed for loop with break under IDO 7.1
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

`func_802F89A4` in `aero-fighters-assaul` (70 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`). The saved best (score 60) had only a single reordered instruction pair in the loop preheader: the target emitted `lui $at, %hi(D_80344580); lwc1 $f20, %lo(D_80344580)($at); move $s0, $zero; addiu $s1, $zero, 0x18`, while our `goto` loop emitted `move $s0, $zero` between `lui` and `lwc1`.

The source change, and the measured result before and after (scores, the judge used):

Rewrote the m2c byte-strided `goto` loop with a guarded body:
```c
    var_s0 = 0;
loop_3:
    temp_a1 = *(s16 *)((s8 *)*(s8 **)(arg0 + 0x48) + var_s0);
    if (temp_a1 >= 0) {
        func_80302908((void *)temp_s2, (s32)temp_a1, temp_fs0, 1.0f);
        var_s0 += 2;
        if (var_s0 != 0x18) {
            goto loop_3;
        }
    }
```
into an element-indexed `for` loop with an early `break`:
```c
    for (var_s0 = 0; var_s0 < 12; var_s0++) {
        temp_a1 = ((s16 *)(*(s8 **)(arg0 + 0x48)))[var_s0];
        if (temp_a1 < 0) {
            break;
        }
        func_80302908((void *)temp_s2, (s32)temp_a1, temp_fs0, 1.0f);
    }
```
Measured with `fast_judge.py` and verified via app MCP `compile_and_diff`: **60 -> 0** (byte-identical match, both with `temp_fs0 = 0.05f` and with `0.05f` inlined).

Implemented as Rust-only `decomp-repair` family `byte_stride_goto_for_break` (`RetroReversing/decomp-repair#3327`).

Failed experiments that would otherwise be repeated:

- Inlining `0.05f` directly into `func_80302908` while keeping the `goto` loop: 60 (unchanged).
- Rewriting the `goto` loop as a `do { ... } while (var_s0 != 0x18);` byte-strided loop: 60 (unchanged).
- Staging `1.0f` in a local `f32` before or after `temp_fs0 = 0.05f`: 60 (unchanged).
- Moving `var_s0 = 0;` relative to `temp_fs0 = 0.05f` (recorded by earlier agents): 60 (unchanged).

What is controlled evidence and what is one function:

Single-function observation on `func_802F89A4`. Hypothesis (not confirmed in IDO source, which is proprietary): keeping `var_s0 = 0;` as a standalone statement before `loop_3:` lets IDO's scheduler interleave `move $s0, $zero` inside the preceding `lui`/`lwc1` pair, whereas writing an element-indexed `for` loop causes IDO's loop optimizer to synthesize the strength-reduced byte-stride counter (`0`, `+2`, `0x18`) in the loop preheader after the hoisted float load.
