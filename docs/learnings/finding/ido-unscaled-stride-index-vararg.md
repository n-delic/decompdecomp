---
title: IDO 7.1 unscaled 2D stride index local and missing $a1 vararg behind a do/while(0) local minimum
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
families: [unscaled_stride_index_vararg]
date: 2026-12-14
---

## Symptom

A 97-instruction N64 terrain-tile lookup (`aero-fighters-assaul`, `func_80211984`, built with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) stalled at score 55 across 87 attempts with only 11 register-allocation rows differing:

- `temp_lo` (grid `tx`), `temp_lo_2` (grid `ty`), and the 2D sum `w * ty + tx` were each shifted up by one register (`$a2`, `$a3`, `$at` instead of the target's `$a1`, `$a2`, `$a3`).
- The saved best had three intertwined artefacts:
  1. A `do { if (...) { return 0; } } while (0);` fence wrapped around the bounds check.
  2. A 1-argument call `func_80231A24(D_80252D7C)` to a varargs debug logger (`"uvTileGetOffs: terra %d not in Dataset\n"`), omitting `arg0` even though target assembly copied `$a0` into `$a1` (`or $a1, $a0, $zero`) before `jal func_80231A24`. Because the callee is variadic, signature checks accepted the 1-arg call.
  3. Reusing `arg0` to hold the scaled byte offset `((w * ty) + tx) * 0x4C` (with the expression also duplicated inside the first `*arg3` store).

## Source change and measured results (standalone `fast_judge.py` and live `compile_and_diff`)

All three changes were required together to leave the score-55 local minimum:

| Variant | Edit relative to saved best (55) | Score |
| :--- | :--- | ---: |
| Saved best | `do/while(0)` + 1-arg call + reused `arg0 = (w * ty + tx) * 0x4C` | 55 |
| Unfence only (`plain.c`) | Remove `do/while(0)` | 290 |
| 2nd arg only | Add `arg0` to `func_80231A24(D_80252D7C, arg0)` | 55 |
| Unscale index only | Fresh `s32 idx = w * ty + tx;` with `idx * 0x4C` at both uses | 325 |
| Unfence + 2nd arg | Remove `do/while(0)` + add `arg0` | 55 |
| Unscale + 2nd arg | Fresh unscaled `idx` + add `arg0` (keep `do/while(0)`) | 55 |
| Unscale + unfence | Fresh unscaled `idx` + remove `do/while(0)` (1-arg call) | 270 |
| **All three together** | **Remove `do/while(0)` + `func_80231A24(D_80252D7C, arg0)` + `s32 idx = w * ty + tx;`** | **0** |

The same clean C written with typed `Tile` (size `0x4C`), `Terra`, and `Dataset` structs (`idx = terra->w * ty + tx; *arg3 = terra->tiles[idx].f30; *arg4 = terra->tiles[idx].f34;`) also scored **0** (exact match, verified via `compile_and_diff`).

## Failed experiments that would otherwise be repeated

- Trying `ido-5.3 -O2` (350 on `plain.c`, 115 on 2-arg fenced) or `ido-7.1-ncc -O2` (failed to compile) did not help; `ido-7.1 -O2` is the exact compiler.
- Inlining `terra->w * ty + tx` directly into both `*arg3 = terra->tiles[...].f30` and `*arg4 = terra->tiles[...].f34` without an `idx` local scored 1895 (IDO did not CSE the 2D index across the `*arg3` store).
- Storing the scaled byte offset `idx = (terra->w * ty + tx) * 0x4C` in a fresh local scored 265; storing the unscaled element index `idx = terra->w * ty + tx` is what gives `$a3` to the sum and `$a0` to the shift-add-sub `* 0x4C` product.
- Reusing `arg0` for `temp_lo` (while keeping `do/while(0)`) moved `temp_lo` into `$a1` (55 -> 40, or 20 without `do/while(0)`), but left `temp_lo_2` in `$a3` and the sum in `$at`.

## Controlled evidence vs. single function

- **Controlled ablation (single function):** All 8 combinations of `{unfence, 2nd arg, unscaled idx}` were measured against the exact judge on `func_80211984`, proving that each single edit and each pair is neutral or regressive (55–325) while the 3-way combination reaches 0.
- **Automation:** Implemented as Rust-only `decomp-repair` family `unscaled_stride_index_vararg` (RetroReversing/decomp-repair#3319), verified via `decomprepair run` + `fast_judge.py` to produce the score-0 child directly from the score-55 saved best.
