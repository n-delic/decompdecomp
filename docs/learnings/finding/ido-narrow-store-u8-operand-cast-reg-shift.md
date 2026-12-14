---
title: IDO 7.1 (u8) operand cast inside byte store consumes a round-robin temp register ($t0 -> $t1)
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

## Symptom and compiler

On `aero-fighters-assaul` `func_802C9D00` (100 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), the saved best (score **50**, 10 register-only rows) matched every instruction and order except that `$t0` was absent from the target assembly and every `ugen` round-robin temporary from `addiu $t1, $v1, -1` onward was shifted by +1 (`$t0..$t4` in ours vs `$t1..$t5` in the target):

- Target: `$t6` (`5`), `$t7` (`&D_80327008`), `$t8` (`&D_80327050`), `$t9` (`&D_80327098`), [skipped `$t0`], `$t1` (`var_v1 - 1`), `$t2` (`-1`), `$t3` (`0x10`), `$t4` (`0xE0`), `$t5` (`1`).
- Saved best: `*(s8 *)((s8 *)arg0 + 0x32) = (s8) (var_v1 - 1);` allocated `$t0` for `var_v1 - 1`, shifting the remaining four temporaries to `$t1..$t4`.

## Source change and measured result

Push the narrow cast onto the variable operand as an unsigned narrow cast before the subtraction:

```c
// Before (score 50, 10 regalloc rows):
*(s8 *)((s8 *)arg0 + 0x32) = (s8) (var_v1 - 1);

// After (score 0, 100/100 instructions, verified via compile_and_diff rev 70a931fe74e695f8ca06):
*(s8 *)((s8 *)arg0 + 0x32) = (u8) var_v1 - 1;
```

- Single-edit `fast_judge.py` score: **50 → 0** (exact match).
- Confirmed byte-identical via `compile_and_diff` (revision `70a931fe74e695f8ca06`, 100/100 instructions, no scaffolding, no profile change).

Hypothesis (not confirmed in IDO source): casting `var_v1` to `(u8)` before `- 1` introduces an unsigned 8-bit narrowing (`& 0xFF`) that causes IDO 7.1's `ugen` to consume `$t0` from the round-robin register ring before eliminating the redundant mask on the `sb` store (since `((x & 0xFF) - 1) & 0xFF == (x - 1) & 0xFF`). Because `$t0` was consumed, `addiu` receives `$t1` and all subsequent round-robin temporaries advance by one (`$t2..$t5`).

## Failed experiments

All measured on `func_802C9D00` with `fast_judge.py` under `ido-7.1 -O2`:

- `(s8) var_v1 - 1` (signed cast on operand) and `var_v1 - 1` (no cast): **50** (unchanged).
- `ido-5.3 -O2`: **50** (unchanged); `ido-7.1-ncc -O2`: compile error (`None`).
- Retyping `var_v1` to `u32` (**250**), `s8` (**350**), `s16` (**350**), `u8` (**426**).
- Reading back `*(s8 *)((s8 *)arg0 + 0x19) - 1`: **320** (emits `lb`).
- Chaining the zero stores `0x1B = 0x30 = 0` (**385**) or `0x30 = 0x1B = 0` (**340**).
- Struct retyping of `arg0` (**404–676**), `extern s32 D_...[]` (**50**), stride struct array `&D_80327008[0..2]` (**50**), `s32 zero = 0` (**56**), `else if` clamp (**515**), `void func_8021B838` + `f32 sp38[16]` (**56**).

## Automation and scope

- Automated as Rust-only `decomp-repair` family `narrow_store_unsigned_operand_cast` (`src/modules/narrow_store_unsigned_operand_cast.rs`), which rewrites `ident +/- const` in narrow (8-bit / 16-bit) stores to `((u8)|(u16)) ident +/- const`.
- Controlled evidence: single-line diff measured with `fast_judge.py` (50 → 0) and confirmed byte-identical in the running app via `compile_and_diff`.
