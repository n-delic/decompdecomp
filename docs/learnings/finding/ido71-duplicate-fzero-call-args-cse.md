---
title: IDO 7.1 CSEs two 0.0f call args into mtc1/mfc1 unless one is written as integer 0 to an f32 param
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:

`func_802CD504` (53 instructions, `aero-fighters-assaul`, N64, profile above) calls a 5-argument callee
(`func_8021CEF8(9, 3, 0.0f, 0, 0)`) whose target loads both `$a2` and `$a3` with `addiu $aN, $zero, 0x0`
(the IDO 7.1 float-zero-in-integer-register form). The saved best had prototype
`void func_8021CEF8(s32, s32, f32, void *, s32);` and scored 200 on the single differing instruction
(`move $a3, $zero` instead of `addiu $a3, $zero, 0x0`).

The source change, and the measured result before and after (scores, the judge used):

Changing only the 4th parameter of the prototype from `void *` to `f32` — leaving the call as
`func_8021CEF8(9, 3, 0.0f, 0, 0);` — scored **0** (byte-identical) in the app's judge (`200 -> 0`).

Failed experiments that would otherwise be repeated:

Changing both the prototype parameter to `f32` AND the 4th call argument from `0` to `0.0f`
(`func_8021CEF8(9, 3, 0.0f, 0.0f, 0)`) regressed to **500**: IDO 7.1 CSEs the two `0.0f` float literals into
`mtc1 $zero, $f0` followed by `mfc1 $a2, $f0` and `mfc1 $a3, $f0`. Keeping integer `0` at the call site while
typing the parameter `f32` prevents the CSE and emits `addiu $a2, $zero, 0x0; addiu $a3, $zero, 0x0`.

What is controlled evidence and what is one function:

Controlled: the same function judged with only the 4th parameter and 4th argument varied:
- `(s32, s32, f32, void *, s32)` + `(9, 3, 0.0f, 0, 0)` -> 200 (`move $a3, $zero`)
- `(s32, s32, f32, f32, s32)` + `(9, 3, 0.0f, 0.0f, 0)` -> 500 (`mtc1 $zero, $f0; mfc1 $a2, $f0; mfc1 $a3, $f0`)
- `(s32, s32, f32, f32, s32)` + `(9, 3, 0.0f, 0, 0)` -> 0 (byte-identical)

Repair family `call_arg_li_zero_float` (`RetroReversing/decomp-repair#3623`) now emits the prototype-only `f32`
retype (keeping `0`) when a sibling argument in the same call is already `0.0f`, and also emits dropping one
duplicate `0.0f` back to `0` when both parameters are already `f32`.
