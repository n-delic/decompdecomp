---
title: IDO 5.3 `!(expr != 0)` burns one temp for `sltu`+`sltiu` where `(expr != 0) == 0` burns two and IDO 7.1 burns zero
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-14
---

## What the function looked like

`func_80291BF0` (108 instructions, N64 `aero-fighters-assaul`, project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), a C++ virtual method (slot 2 of `D_8033F140`).

The target checks a `u8` flag at `0xAC8($a0)` twice (before and after a call block), emitting a CSE'd `sltu`/`sltiu` pair into `$v0` each time:

```asm
lbu   $v0, 0xAC8($a0)
sltu  $t6, $zero, $v0
sltiu $v0, $t6, 0x1
beqz  $v0, .L80291CC8
...
lbu   $t7, 0xAC9($a0)      # round-robin temp advances by 1 ($t6 -> $t7)
```

and after the call block:

```asm
lbu   $v0, 0xAC8($s0)
sltu  $t0, $zero, $v0
sltiu $v0, $t0, 0x1
beqz  $v0, .L80291D04
...
lbu   $t1, 0xAC9($s0)      # round-robin temp advances by 1 ($t0 -> $t1)
```

The saved best (score 56, 72 attempts) had two compounded traps:
1. It kept `s32 sp30;` as a 4-byte scalar instead of `f32 sp30[16];` (passed to `math_mtx4Identity`) and declared four redundant m2c locals (`sp28`, `temp_v0`, `var_v0`, `temp_a1`), each reserving a 4-byte IDO top-of-frame slot. Promoting `sp30` to `f32[16]` without dropping all four scalar locals inflated the frame to `0x78`/`0x80` vs target `0x70`.
2. Even with the exact `0x70` frame, `((x != 0) == 0) != 0` created a three-way temp-allocation split:
   - Under `ido-7.1 -O2`: `sltu $v0, $zero, $v0; sltiu $v0, $v0, 1` overwrites `$v0` in place (burns **0** `$t` regs; downstream temps off by `-1` / `-2`, score **100**).
   - Under `ido-5.3 -O2`: `((x != 0) == 0) != 0` (and `var_v0 = (x != 0) == 0;`) emits `sltu $t6, $zero, $v0; sltiu $v0, $t6, 1` but skips `$t7` (burns **2** `$t` regs; downstream temps off by `+1` / `+2`, score **90**).
   - Under `ido-5.3 -O2`: `(!(x != 0)) != 0` emits `sltu $t6, $zero, $v0; sltiu $v0, $t6, 1` and advances the round-robin counter by **1** (`$t6 -> $t7`, `$t0 -> $t1`), matching byte-identically (**score 0**).

## Source change and measured result

Measured with `fast_judge.py` and confirmed byte-identical in the running app via `compiler_experiments` + `suggest` (trial `04f699f4a4f80389e1c9`, per-function `ido-5.3` profile):

| Candidate | `ido-7.1 -O2` | `ido-5.3 -O2` |
| :-- | --: | --: |
| Saved best (`s32 sp30`, 4 scalar locals, `& 0xFFFFu` chain) | 56 | 96 |
| `f32 sp30[16]`, 3 scalar locals (`cand2.c`, frame `0x78`) | 106 | 96 |
| `f32 sp30[16]`, 0 scalar locals, `((x != 0) == 0) != 0` (`cand4.c`, frame `0x70`) | 100 | 90 |
| `f32 sp30[16]`, 0 scalar locals, `(!(x != 0)) != 0` + `894.0f`/`899.0f` (`cand6.c`) | 100 | **0** |

Controlled 15-line minimal reproducer (`snip2.c`, two `if`s sharing the same `u8` flag across a call):
- `ido-7.1`: both `((p[0] != 0) == 0) != 0` and `(!(p[0] != 0)) != 0` emit `sltu $v0, $zero, $v0; sltiu $v0, $v0, 1; ...; lbu $t6, 1($a0)` (0 temps).
- `ido-5.3`: `((p[0] != 0) == 0) != 0` emits `sltu $t6, $zero, $v0; sltiu $v0, $t6, 1; ...; lbu $t8, 1($a0)` (2 temps), whereas `(!(p[0] != 0)) != 0` emits `sltu $t6, $zero, $v0; sltiu $v0, $t6, 1; ...; lbu $t7, 1($a0)` (1 temp).

Hypothesis (unconfirmed in proprietary IDO source): in IDO 5.3's frontend/code generator, `== 0` allocates an intermediate temp for the equality comparison before coalescing into `$v0`, whereas unary `!` emits `sltiu $v0, $t6, 1` directly into the CSE target `$v0`.

## Failed experiments that would otherwise be repeated

- `ido-7.1` / `ido-6.0` / `ido-4.1` with `-O2` or `-O3` on `cand4.c`: all emit `sltu $v0, $zero, $v0` (score 100).
- `ido-7.1-ncc` on `cand4.c`: folds `!= 0` into `bnez` (score 710).
- `((x != 0) == 0)` without outer `!= 0` (`cand3.c`): both IDO 7.1 (710) and IDO 5.3 (940) fold `sltiu; beqz` into `bnez`.
- Reusing `arg2` as the flag local (`arg2 = (x != 0) == 0`): score 260 under both IDO 5.3 and 7.1.
- `register s32 var_v0;`: still reserves a 4-byte IDO frame slot (frame `0x78`, score 100 under IDO 5.3 / 110 under IDO 7.1).

## Evidence scope

- Controlled minimal reproducer (`snip2.c`) across `ido-5.3`, `ido-5.2`, `ido-6.0`, `ido-7.1`, `ido-7.1-ncc`, and `ido-4.1`, plus end-to-end verification on `func_80291BF0` (score 56 -> 0).
- Also directly explains sibling open functions in `aero-fighters-assaul` with the same `sltu $tN, $zero, $v; sltiu $v, $tN, 0x1` single-temp pattern (such as `func_80288208`).
- Automated by Rust-only `decomp-repair` family `ido_not_nonzero_compare` (RetroReversing/decomp-repair#3324).
