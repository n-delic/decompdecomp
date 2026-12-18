---
title: IDO 7.1 cached byte field local and raw strided pointer table deref
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-18
---

## Function and compiler

`aero-fighters-assaul` `func_8021E1BC` (133 instructions, N64), compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (score 140) used raw `u8 *rec` / `u8 *sub` pointers, cached `rec[2]` in an `s32 idx`
local with manual `idx = rec[2];` reloads after every update, and read an 8-byte-strided table
through raw byte arithmetic `*(f32 *)((s8 *)(*(s32 *)(sub + 4)) + idx * 8 + 4)`. Its remaining
diff was one missing `move $v1, $v0` before the `case 0` `bnel` (causing the trailing loop `bc1tl`
offset to be off by one instruction) plus 8 register-allocation differences across `case 0`, `case 1`,
and `case 2`.

## Source change and measured results (`fast_judge.py` / `compile_and_diff`)

Replacing the three coupled idioms together took the saved best from **140 -> 0**:

1. Drop the cached `s32 idx` local (`idx = rec[2]` and all reloads), reading `rec[2]` directly and
   writing `rec[2] = idx + 1` / `rec[2] = idx - 1` as `rec[2]++` / `rec[2]--`.
2. Lift the raw strided pointer-table read `*(f32 *)((s8 *)(*(s32 *)(sub + 4)) + rec[2] * 8 + 4)`
   into a typed 8-byte struct pointer index `(*(Entry **)(sub + 4))[rec[2]].unk4`.
3. Commute the `case 0` backward-wrap sum from `(sub[0] + rec[2] - 1) % sub[0]` to
   `(rec[2] + sub[0] - 1) % sub[0]` (without this commute, the minimal transform scores 5).

Controlled ablation (all judged with `fast_judge.py` under the exact profile):

| Variant | Score |
| --- | --- |
| Saved best (`u8 *rec`/`sub`, `s32 idx`, raw `(s8 *)(*(s32 *)(sub + 4)) + idx * 8 + 4`) | 140 |
| Full typed structs (`Rec`/`Sub`/`Entry *`) + `if (> 0.0f) return; while (<= 0.0f)` | 0 |
| Same, keeping `if (!(0.0f < x) && (x <= 0.0f)) do ... while` | 0 |
| Same, keeping `extern s32 gRecordPool24` and separate `Sub *` cast | 0 |
| Minimal transform on saved best (`u8 *rec`/`sub`, no `idx`, `++`/`--`, `Entry *`, `rec[2] + sub[0] - 1`) | 0 |
| Minimal transform without commuting `sub[0] + rec[2] - 1` | 5 |
| Full match with `rec->unk2 = rec->unk2 +/- 1` instead of `++`/`--` | 230 |
| Full match with `void *unk4` + `*(f32 *)((u8 *)sub->unk4 + rec->unk2 * 8 + 4)` | 1645 |
| Saved best with typed structs but keeping `s32 idx` cache local | 140 |
| Saved best dropping `idx` without lifting the raw `(s8 *)(*(s32 *)...)` table deref | 1645 |

Automating family: `decomp-repair` `ido_cached_byte_field_inline`.

## Failed experiments that would otherwise be repeated

- Swapping `case 1` (`sub[0] == idx`) or `case 2` (`sub[0] == idx + 1`) comparison operands alone
  stayed at 140.
- Commuting `sub[0] + idx - 1` -> `idx + sub[0] - 1` while keeping `idx` regressed to 145.
- Retyping `idx` to `u8` regressed to 435; inverting `if (sub[9] == 0)` regressed to 590; ternary
  in `case 0` regressed to 145.
- Dropping `idx` without also lifting the raw strided pointer-table deref regressed to 1645.

## Scope of evidence

Controlled ablation on one function (`func_8021E1BC` in `aero-fighters-assaul`). The compiler
explanation (hypothesis: raw `(s8 *)` byte-pointer arithmetic on the table pointer disrupts IDO 7.1's
aliasing/register allocation around the uncached `u8` field `rec[2]`) was not verified in compiler
source because IDO 7.1 has no source.
