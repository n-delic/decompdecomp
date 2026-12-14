---
title: IDO 7.1 hoists trailing if-return constant before inner compare when sunk past else return
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
families: [if_tail_return_past_else]
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

`aero-fighters-assaul` `func_803030A8` (22 instructions, N64, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
The function calls `func_80303100(arg0)` and, if non-zero, loads two floats (`*(f32 *)((s8 *)temp_v0 + 4)` and `*(f32 *)((s8 *)arg0 + 0x14)`) and returns `1` if the first is less than the second, `0xFF` otherwise; if the call returns 0, it returns `0`.

In the target assembly, `addiu $v0, $zero, 0xff` is scheduled immediately before `c.lt.s $f4, $f6` so `bc1f .L48` jumps directly to the epilogue, followed by `b .L48; addiu $v0, $zero, 1`, and then `.L40: b .L48; move $v0, $zero` immediately before the epilogue `.L48`.

The source change, and the measured result before and after (scores, the judge used):

Moving the `if`-arm's trailing `return 0xFF;` out of the `if` block to after `else { return 0; }`:

```c
// Before (score 80):
if (func_80303100(arg0) != 0) {
    temp_v0 = *(void **)arg0;
    if (*(f32 *)((s8 *)temp_v0 + 4) < *(f32 *)((s8 *)arg0 + 0x14)) {
        return 1;
    }
    return 0xFF;
}
return 0;

// After (score 0, byte-identical):
if (func_80303100(arg0) != 0) {
    temp_v0 = *(void **)arg0;
    if (*(f32 *)((s8 *)temp_v0 + 4) < *(f32 *)((s8 *)arg0 + 0x14)) {
        return 1;
    }
} else {
    return 0;
}
return 0xFF;
```

- Measured with `fast_judge.py` and confirmed via `setup.py try` (`compile_and_diff`, rev `b754d046a99574e6f72d`): **80 -> 0** (exact match).
- Automated in `RetroReversing/decomp-repair` as the Rust-only `if_tail_return_past_else` family (`decomprepair propose --only if_tail_return_past_else` on the saved best emits 1 child scoring 0).

Failed experiments that would otherwise be repeated:

- `s32 ret = 0xFF;` before or after the loads with `if (a < b) ret = 1; return ret;` (425–810; IDO puts `ret` in `$v1` and emits an extra move or expands frame).
- Explicit `if (...) { ... return 1; } else { return 0xFF; } else { return 0; }` (80, unchanged).
- Ternary `? 1 : 0xFF` (325) and nested ternary (300).
- Early `if (func_80303100(arg0) == 0) return 0;` (320) and `u8` return type with `-1` (80).
- Other IDO compilers/levels on the `score 80` source (`ido-5.3 -O2`/`-O3`, `ido-7.1 -O3`, `ido-7.1-ncc -O2` all scored 80; `-O1` scored 597).

What is controlled evidence and what is one function:

- Verified on one function (`aero-fighters-assaul` `func_803030A8`, 80 -> 0) and covered by unit tests in `decomp-repair` `if_tail_return_past_else`.
- Hypothesis (not confirmed in IDO source): placing `return R1;` after `else { return R2; }` keeps `else { return R2; }` as an explicit branch (`b .L_epilogue; move $v0, $zero`) and lets `uopt`/`ugen` hoist `addiu $v0, $zero, R1` ahead of the inner `c.lt.s` so `bc1f` branches directly to the epilogue.
