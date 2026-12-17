---
title: IDO -O2 guarded record-pointer goto walk rewritten as typed struct-array for-loop
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-17
---

## Symptom & compiler

N64 32-instruction range checker (`func_8022B2F4` in `aero-fighters-assaul`) compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (score 135) had every instruction right except a 3-way register rotation across
`$a1/$a2/$a3` (`gMemBlockCount`, `gMemBlockRanges` pointer, loaded field `temp_a1`) and `addu $v0, $a0, $a1`
scheduled before `move $v1, $zero` instead of after it. Its source was an m2c guarded backward-`goto`
pointer walk (`s32 *var_a3 = &gMemBlockRanges; ... var_a3 += 2;`) with raw byte-offset derefs
`(*(u32 *)((char *)(var_a3) + 0))` and `(*(u32 *)((char *)(var_a3) + 4))`, plus search scaffolding
(`s32 *__base_D_80275E70 = &gMemBlockCount;` and `/*__repair_loop_weight*/do { temp_v0 += arg1; } while (0);`).

## Source change & measured result

Replacing the guarded pointer-walk `goto` loop (and its `__base_*` alias and `do { } while (0)` fence)
with a typed 2-word record struct (`typedef struct { u32 a; u32 b; } Range;`) and a plain indexed `for` loop
`for (i = 0; i < gMemBlockCount; i++)` indexing `((Range *)&gMemBlockRanges)[i].a` / `.b` lets IDO's loop
optimizer strength-reduce the record cursor itself, fixing both the 3-way register rotation and the entry
instruction order in one step:

- Saved best (`fast_judge.py` / app `compile_and_diff`): `135 -> 0` (byte-identical, 32/32 instructions).
- Automated in Rust-only `decomp-repair` family `record_cursor_goto_for` (PR #3590): `decomprepair propose`
  on the saved best emits a child that `fast_judge.py` scores `0`.

## Failed experiments / ablations

- Stripping scaffolding (`__base_*` and `do { } while (0)`) while keeping the pointer-walk `goto` loop: `355` (worse).
- Moving `var_v1 = 0` before `temp_v0 = arg0 + arg1` in the pointer-walk `goto` loop: `215` (worse).
- Inlining `arg0 + arg1` into the `if` conditions inside the typed `for` loop (`v5_range_struct_for`,
  `v6_range_struct_do_while`, `v8_range_struct_while`): `50` (needed `end = arg0 + arg1` before the loop).
- Combining the two range checks with `||` into one `if`: `500–550` (worse).
- Keeping `__base_*` + `do { } while (0)` with the typed `for` loop (`a5_keep_base_and_fence`): `1835` (much worse;
  scaffolding removal and the typed `for` loop only pay off together).
- Keeping `temp_a1 = ((Range *)&gMemBlockRanges)[i].f0;` and `temp_v0 = arg0; temp_v0 += arg1;` with the typed
  `for` loop and cast `((__repair_rec *)&gMemBlockRanges)[i].f0` (`a6_cast_with_temp_a1`): `0` (exact).

## Controlled vs single-function evidence

Single-function observation on `func_8022B2F4` (IDO 7.1 `-O2`). The ablation confirms that removing the
`__base_*` alias and `do { } while (0)` fence together with converting the strided pointer-walk `goto` loop
into a typed struct-array `for` loop is sufficient to move `135 -> 0` in one step.
