---
title: IDO 5.3 emits move $tN, $v0 before dual sb on chained float-to-u32 byte stores (IDO 7.1 omits the move)
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

## Symptom and compiler signal

In `aero-fighters-assaul` `func_802281A4` (215 instructions, N64, Paradigm `uv` light-buffer builder), the project default profile was `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

After each `float -> u32` inline conversion (which produces its result in `$v0` while saving/restoring FCSR via `cfc1`/`ctc1 $t7`/`$t9`/`$t1`), the target emits a round-robin copy out of `$v0` followed by two byte stores of that copy (writing `Light_t.colc[i]` and `Light_t.col[i]`):

```mips
move  $t8, $v0
sb    $t8, 4($s0)
sb    $t8, ($s0)
ctc1  $t7, $31
```

Under `ido-7.1 -O2`, clean chained byte stores (`dst[0] = dst[4] = (u32)(...)`) omit `move $t8, $v0` and store `$v0` directly (`sb $v0, 4($s0); sb $v0, ($s0)`), shifting all subsequent round-robin temp registers (`$t9`, `$t1`, `$t4`, `$t6`, `$t8`). Under `ido-5.3 -O2` with the exact same flags, the same chained byte stores emit `move $t8, $v0; sb $t8, 4($s0); sb $t8, ($s0)` naturally.

## Source change and measured results

Starting from the saved best (score **110** under `ido-7.1 -O2`, 22 regalloc diffs, containing m2c-split pointer arithmetic `temp_t3 = gLightGfxCount * 0x10; temp_a0 = gLightGfxCount + 1; ...` and permuter scaffolding `^ 0`, `& 0xFFFFFFFFFFFFFFFFu`, `__repair_narrow_temp_v0`):

1. Replace the manual stride + pre-increment with indexed post-increment `temp_s0 = gLightGfxBuffer0[gActiveBufferIdx][gLightGfxCount++];` and clean chained byte stores `temp_s0[0] = temp_s0[4] = (u32)(...);` (removing all scaffolding):
   - `ido-7.1 -O2`: **420** (3 missing `move $tN, $v0` + cascading temp register shift; everything before the first `move` matches 100%).
   - `ido-5.3 -O2`: **0** (exact match in both `fast_judge.py` and app `compiler_experiments` / `suggest`).

## Failed experiments under `ido-7.1 -O2`

- `u8 v = (u32)(...); temp_s0[0] = v; temp_s0[4] = temp_s0[0];` -> **15** in `fast_judge.py` / **60** in app (`move $t8, $v0` appears, but one store still uses `$v0` instead of `$t8`).
- `u32 v = (u32)(...); temp_s0[4] = v; temp_s0[0] = temp_s0[4];` -> **60** (same single-store `$v0` + reversed store order).
- `s32 c = (s8)v; temp_s0[4] = c; temp_s0[0] = c;` -> **330** (emits `move` with both `sb` using the destination, but allocates `c` to `$v0` and `v` to `$v1`).
- `ido-7.1 -O2 -g3` -> **1190**.

## Scope

One-function verified observation (`func_802281A4` in `aero-fighters-assaul`). When an IDO N64 function configured as `ido-7.1 -O2` is missing only `move $tN, $v0` between an inline `float -> u32` sequence and chained `sb` stores (with all earlier instructions matching), test `ido-5.3 -O2` via `compiler_experiments` before trying narrowing-temp or read-back workarounds.
