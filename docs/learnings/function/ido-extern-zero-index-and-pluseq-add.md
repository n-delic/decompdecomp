---
title: IDO 7.1 extern zero-index to scalar, condition-load staging before flag store, and += staging for add.s operand order
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

## Case

`aero-fighters-assaul` (N64), `func_802E8FAC` (225 instructions), compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
Saved best was at score **408** (frame `0x88` vs target `0x80`, 38 regalloc, 18 stack, 5 reordered, 2 operand), held back by parameter-copy/fence scaffolding, stack-slot ordering, a misplaced `sp7F = 0` inside the `if` branch, an unsized `extern f32 D_80344088[];` array, and a commutative `add.s` operand swap.

## Source changes and measured results (`fast_judge.py` / `ido-7.1`)

1. **Drop `u8 *arg0_in` copy + reorder locals (`limit`, `temp_fv1`, `var_a0`, `sp68..sp58` descending) + stage `*(s16 *)(arg0 + 0x80)` in `temp_v0`:** **408 -> 384** (frame `0x88` -> exact `0x80`; all upper slots `0x88..0x58` exact).
2. **Stage `if` condition load before flag store:**
   `var_a0 = *(s32 *)(arg0 + 0x60); sp7F = 0; if (var_a0 == 0x18)` instead of `if (*(s32 *)(arg0 + 0x60) == 0x18) { sp7F = 0; ... }`: **384 -> 204** (-180, zero reordered rows).
3. **Replace `do { do { limit = 0.0f; } while (0); } while (0);` fence with difference staging:**
   `((limit = *(f32 *)(arg0 + 0xC0) - func_802AEE88(...)) <= 0.0f)`: **204 -> 159** (-45; prevents IDO from folding `(a - b) <= 0.0f` to `a <= b` while freeing `$f4`/`$f6`).
4. **Commute negated-call float product (`-f(x) * y` -> `y * -f(x)`):** **159 -> 140** (-19; swaps `$f4`/`$f6` and frees a 4-byte CFE temp slot, aligning `temp_a1` to `0x38($sp)`).
5. **Stage `0x60($s0)` into `var_a0` (not `temp_v0`) before `sp7F = 0`:** **140 -> 120** (-20).
6. **Inline single-use `temp_fv1` at trailing float compare (`if (*(f32 *)(arg0 + 0x58) < *(f32 *)(arg0 + 0x5C))`):** **120 -> 85** (-35; fixes 7 trailing float regalloc rows).
7. **Split reused `var_a0` into dedicated `s32 mode` for `sGameMode` across `jal` (and drop `void *sp3C`):** **85 -> 30** (-55; fixes all 11 `$t3`..`$t7` regalloc rows).
8. **Retype single-element `extern f32 D_80344088[];` (`D_80344088[0]`) to scalar `extern f32 D_80344088;` (`D_80344088`):** **30 -> 20** (-10; fixes `lwc1 $f18`/`$f8` swap). Implemented as Rust-only `decomp-repair` family `extern_zero_index_to_scalar` (PR #3774, verified 30 -> 20 via `decomprepair run`).
9. **Drop redundant `temp_v0` (reuse `sp78` for `*(s16 *)(arg0 + 0x80)`) and bind `sp3C = arg0 + 0xC8`:** **20 -> 15** (-5; zero stack diffs, `0x3c($sp)` and `0x38($sp)` both exact).
10. **Stage commutative float sum via `+=` (`*(f32 *)(arg0 + 0x108) = expr; temp_fv1 = sp58; temp_fv1 += expr; var_fa1 = temp_fv1;`):** **15 -> 5 -> 0** (exact match). Swapping `sp58 + expr` <-> `expr + sp58` alone stayed at score 5 (`add.s $f14, $f2, $f18` in both orders; hypothesis: IDO uopt/ugen orders commutative `add.s` operands by expression tree weight, so loading `sp58` into `temp_fv1` and adding with `+=` forces `$f18` first: `add.s $f14, $f18, $f2`).

## Failed experiments

- `ido-7.1-ncc` on `best.c` / `plain.c` scored 1066 / 1091; `func_802E8FAC` is `ido-7.1`, not `ido-7.1-ncc`.
- Swapping `sp58 + (*(f32 *)(arg0 + 0x84) * arg2)` to `(*(f32 *)(arg0 + 0x84) * arg2) + sp58` (or using `*(f32 *)(arg0 + 0x108)`) produced identical `add.s $f14, $f2, $f18` (score 5).
- Retyping `sp58` as `f32 sp58[1]` regressed 5 -> 955; `*(&sp58)` stayed at 5.

## Controlled vs single-function evidence

- Controlled: `extern_zero_index_to_scalar` tested in isolation via `decomprepair run` + `fast_judge` (30 -> 20); `temp_fv1 = sp58; temp_fv1 += expr;` tested in isolation against `temp_fv1 = sp58 + expr;` (5 -> 0).
- Single-function: overall 408 -> 0 chain on `aero-fighters-assaul/func_802E8FAC` (still retains the `else`-branch `__fence_arg0` `do { do { ... } while (0); } while (0);` wrapper from the saved best).
