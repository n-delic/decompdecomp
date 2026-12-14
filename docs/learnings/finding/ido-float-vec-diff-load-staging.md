---
title: IDO 7.1 vector-difference float register order requires staging all field loads into separate locals before subtractions
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

### Symptom and context

`func_802D3F44` in `aero-fighters-assaul` (53 instructions, N64, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), a C++ virtual method computing a 2D or 3D Euclidean distance from `arg0 + 0x5C/0x60/0x64` to an output vector `sp40/sp3C/sp38`.

The saved best (score 50, frame `0x50` exact) had only 10 float register differences in the join block:
- Target loads `0x5C($s0)` into `$f0`, `0x40($sp)` into `$f4`, `0x60($s0)` into `$f2`, `0x64($s0)` into `$f12`, computes `dx` into `$f6` (spilled to `0x34($sp)`), `dy` into `$f14`, `dz` into `$f16`, and squares `dx` with `mul.s $f4, $f18, $f18`.
- The saved best mixed `volatile` pre-loads with in-place `-=` (`temp_fa1 = *(volatile f32 *)(arg0 + 0x60); temp = *(volatile f32 *)(arg0 + 0x64); sp34 = *(f32 *)(arg0 + 0x5C) - sp40; temp_fa1 -= sp3C; temp_ft4 = temp - sp38;`) and duplicated the `x` difference in the square (`((*(f32 *)(arg0 + 0x5C) - sp40) * sp34)`). That tied `0x60($s0)` to `temp_fa1`'s destination register (`$f14`), shifted `0x5C`/`0x40`/`0x64`/`dx` to `$f4`/`$f6`/`$f0`/`$f2`, and produced `mul.s $f4, $f2, $f18`.

### Source change and measured scores (standalone app judge + live `compile_and_diff`)

1. **Combined load staging + duplicate square fold (`50 -> 14`):**
   - Stage all three component loads in field order (`0x5C`, `0x60`, `0x64`) into separate plain `f32` locals (`x`, `y`, `z`, dropping `volatile`) before all three subtractions (`sp34 = x - sp40; temp_fa1 = y - sp3C; temp_ft4 = z - sp38;`), AND replace `((*(f32 *)(arg0 + 0x5C) - sp40) * sp34)` with `sp34 * sp34`.
   - Eliminates all 10 float register mismatches in one step; only the stack frame grows by +8 (`0x58` vs `0x50`) because of the extra locals.
2. **Restore `0x50` frame and slot offsets (`14 -> 12 -> 0`):**
   - Drop redundant locals (`__p_tail` parameter copy and single-use `temp_v0` vtable pointer) -> frame returns to `0x50` (score **12**, `sp40..sp34` shifted by +4).
   - Declare `f32 x;` before `sp40` so `sp40/sp3C/sp38/sp34` land at `0x40/0x3C/0x38/0x34` -> **score 0** (byte-identical, verified by live `compile_and_diff`).

### Failed experiments (valley that blocked single-step search)

- Folding `((*(f32 *)(arg0 + 0x5C) - sp40) * sp34)` to `sp34 * sp34` **alone** (without staging `x/y/z`): **50 -> 60** (worse).
- Staging `x/y/z` into separate locals **alone** (without folding the duplicate square): **50 -> 278** (much worse).
- Inlining all three subtractions (`sp34 = *(f32 *)(arg0 + 0x5C) - sp40; temp_fa1 = *(f32 *)(arg0 + 0x60) - sp3C; temp_ft4 = *(f32 *)(arg0 + 0x64) - sp38;`): **685** (worse).
- Reusing `temp_ft4` for `z` or `var_fv0` for `x`/`z`: **81 / 82 / 32** (ties load register to destination/return register).
- `ido-5.3 -O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul`: identical score **50** on the saved best.

### Automation and scope

- Observed on one function (`func_802D3F44`, `ido-7.1 -O2 -mips2`); controlled comparison shows neither the load staging nor the square fold improves the score individually, so they must be emitted together.
- Automated by the Rust-only `decomp-repair` family `float_diff_load_stage`.
