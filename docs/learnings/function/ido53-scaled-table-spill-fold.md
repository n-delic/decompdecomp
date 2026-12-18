---
title: IDO 5.3 scaled table spill fold and void callee return register
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-18
---

## Function and compiler

- Project: `aero-fighters-assaul` (N64), `func_8028F07C` (187 instructions).
- Original project profile: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (saved best score 169; missing `move $v0, $t2` and shifted temporary registers).
- Actual compiler profile: `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (saved best scored 5, differing only in stack frame size `0x50`/`0x48` vs target `0x40`).

## Source change and measured results

Starting from m2c's saved best (`score 169` under `ido-7.1`, `score 5` under `ido-5.3`):
- `best.c` declared three `extern char D_...[];` tables and four extra locals (`s32 sp34; s32 temp_t2; s32 **temp_v1; s32 **sp30;`) to compute `temp_t2 = sp3C * 4; temp_v1 = temp_t2 + D_803235E4; sp30 = temp_v1; sp34 = temp_t2;`, dereferencing `*temp_v1` twice and reading `*((s32 *)((s8 *)D_803236C8 + sp34))` / `*((s32 *)((s8 *)D_803236F0 + sp34))`.
- Promoting the three tables to `extern char *D_...[];`, indexing them directly as `D_...[idx]`, and removing the four scaled-offset/spill locals shrank the `ido-5.3` stack frame from `0x50` to the exact target `0x40` (IDO's own CSE spills `&D_803235E4[idx]` at `0x30($sp)` and `idx * 4` at `0x34($sp)` with `idx` at `0x3C($sp)`).
- Without `best.c`'s `do { update_rgba(0, 0, 0, 0xFF); } while (0);` fence and with `s32 update_rgba();`, `fast_judge.py` under `ido-5.3` scored `15` (3 register rows: `$a3` vs `$v0` on the reload of `idx`). Declaring the actual `void update_rgba(u8, u8, u8, u8);` prototype (no `do-while` scaffolding needed) brought it to `0`, and keeping `best.c`'s `do-while` with only the scaled-table fold also scored `0` (`scaled_table_spill_fold`, decomp-repair PR #3612: `5 -> 0` in one step).

## Failed experiments

- Under `ido-5.3`, keeping `temp_t2` as a manual `off = idx * 4` local while dropping `sp30`/`sp34`/`temp_v1` scored `31` (frame still oversized).
- Changing `idx` to `u8` or `s16` scored `410` (extra masking/extension).
- Changing `idx` between `s32`, `u32`, `register s32`, `register u32` without fixing `update_rgba`'s `void` return type left the 3 `$a3`/`$v0` register rows unchanged (`score 15`).

## Scope of evidence

Single function (`func_8028F07C`) verified with `fast_judge.py` and the live app's `suggest` (`score 0`). The `scaled_table_spill_fold` Rust repair family in `RetroReversing/decomp-repair` (#3612) generalizes the scaled-4-byte offset/pointer spill folding to any function with `extern char/s8/u8[]` tables.
