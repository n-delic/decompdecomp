---
title: IDO -O2 rigid-transform matrix inverse 3x3 transpose loop bounds
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

## Function shape

99-instruction N64 rigid-transform 4x4 matrix inverse built with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`: copies the input 4x4 matrix to a stack matrix, transposes the upper-left 3x3 rotation submatrix via nested `for` loops (IDO unrolls the inner loop by 4 with a remainder loop), zeroes row 3 columns 0..2, applies the negated translation via a helper, and copies back.

The saved candidate had score 350 with only two differing instructions at the outer loop header: the target initialized `$t0 = 0` (`or $t0, $zero, $zero`) with upper bound `3` (`addiu $ra, $zero, 0x3`) and a top-of-loop `blez $t0` skipping `i == 0`, while the saved best had `for (i = 1; i < 4; i++)`.

## Source change and measured result

Changed only the outer loop header from `for (i = 1; i < 4; i++)` to `for (i = 0; i < 3; i++)` (keeping the inner loop `for (j = 0; j < i; j++)` unchanged, which naturally skips `i == 0` via `blez` and transposes only the 3x3 rotation submatrix rather than touching row/column 3):

- Saved best (`for (i = 1; i < 4; i++)`): **350** (app judge and `fast_judge.py`)
- Updated (`for (i = 0; i < 3; i++)`): **0 (byte-identical)** (confirmed by both `fast_judge.py` and the live app judge `compile_and_diff`)

Added Rust-only `decomp-repair` family `for_loop_bound_shift` (`RetroReversing/decomp-repair#3744`), which shifts counted `for (i = A; i < B; i++)` integer literal `(start, bound)` pairs by `-1` or `+1` without touching array dimensions in the body. Verified `./target/release/decomprepair run for_loop_bound_shift` produces the exact byte-identical source from the saved 350 candidate.

## Failed experiments that would otherwise be repeated

Earlier attempts assumed a 4x4 transpose starting at `i = 0` with `i + 1` indexing:

- `for (i = 0; i < 3; i++)` with `j < i + 1` / `j <= i` and `sp50[i + 1][j]` -> 3752–3910 (extra `+1` temp expands frame from `0x90` to `0x98` and breaks the `blez` / `andi $t3, $t0, 3` shape).
- `s32 k = i + 1;` local -> 5831.
- `for (i = 0; i < 3; i++) for (j = i + 1; j < 4; j++)` -> 1774.

## Scope of evidence

Single-function observation (one N64 IDO 7.1 `-O2` matrix inverse). The paired `(start, bound)` shift rewrite (`for_loop_bound_shift`) is general across compilers whenever a counted `for` loop's start and bound literals are both off by 1.
