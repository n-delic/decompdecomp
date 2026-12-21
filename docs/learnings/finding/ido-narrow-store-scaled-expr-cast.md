---
title: IDO 7.1 (s16) cast on inner sum before * 4 in narrow halfword store shifts ugen ring by +2 and unlocks as1 store order
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

## Symptom and compiler

On `aero-fighters-assaul` `func_802228FC` (107 instructions, N64 viewport setup, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), the saved best (score **520**) had scrambled `vscale`/`vtrans` stores and a `temp_a2 + (temp_a2 * 1)` `addu` where the target had `sll $t7, $a2, 1`. A clean typed-struct rewrite (`GfxWindow` with `s16 vscale[4]; s16 vtrans[4];` in natural offset order `vscale[0..3]`, `vtrans[0..3]`) matched the first 85 instructions byte-for-byte, produced the exact target instruction multiset, and assigned the first four `ugen` temps identically (`$t6` for `lh 2($a0)`, `$t7` for `w * 2`, `$t8` for `h * 2`, `$t9` for `w >> 1`), but scored **1580** because:

1. Starting at `addu` (`clipLeft + (w >> 1)`), `ugen` allocated `$t2, $t3, $t4, $t5` instead of the target's `$t4, $t5, $t6, $t7` (+2 skip after `w >> 1`), and at `subu` (`(0xF0 - clipTop) - (h >> 1)`) allocated `$t6, $t7` instead of `$t2, $t3` (another +2 skip after `h >> 1`).
2. Because `h >> 1` landed in `$t5` instead of `$t7`, there was no WAR anti-dependence with `sh $t7, 0x10($a0)`, so `as1` scheduled `sh $t8, 0x12($a0)` ahead of `sh $t7, 0x10($a0)` and left `sll $t7, $a2, 1; sh $t7, 0x10($a0)` late.

## Source change and measured result

Cast the inner parenthesized sum/difference to `(s16)` before multiplying by `4` in both `vtrans[0]` and `vtrans[1]`:

```c
// Before (clean GfxWindow struct in natural order, fast_judge score 1580):
arg0->vtrans[0] = (arg0->clipLeft + (w >> 1)) * 4;
arg0->vtrans[1] = ((0xF0 - arg0->clipTop) - (h >> 1)) * 4;

// After (fast_judge score 0; verified byte-identical via compile_and_diff rev 40ac039aa32dc342502a):
arg0->vtrans[0] = (s16)(arg0->clipLeft + (w >> 1)) * 4;
arg0->vtrans[1] = (s16)((0xF0 - arg0->clipTop) - (h >> 1)) * 4;
```

- Controlled single-edit `fast_judge.py` score on the clean `GfxWindow` form: **1580 → 0** (saved best **520 → 365 → 0**).
- Confirmed byte-identical via `compile_and_diff` (revision `40ac039aa32dc342502a`, 107/107 instructions, no scaffolding, no per-function profile change).

Hypothesis (not confirmed in IDO source): casting the inner sum to `(s16)` before `* 4` inside an `s16` store emits a sign-extend pair (`sll 16; sra 16`) that consumes two slots from IDO `ugen`'s round-robin temporary register ring before the `sh` store eliminates the redundant narrowing (`((s16)x * 4) & 0xFFFF == (x * 4) & 0xFFFF`). That advances `addu` from `$t2` to `$t4` and puts `h >> 1` in `$t7`, creating a WAR anti-dependence on `sh $t7, 0x10($a0)` that causes `as1` to hoist `sll $t7, $a2, 1; sh $t7, 0x10($a0)` into the exact target position.

## Failed experiments

All measured on `func_802228FC` with `fast_judge.py` under `ido-7.1 -O2` unless noted:

- Store-order hill-climb over all 10 viewport statements (370 orderings): best **365** (`vscale[2], w, h, vtrans[0], vscale[1], vscale[3], vtrans[1], vscale[0], vtrans[2], vtrans[3]`).
- Same-line `as1` collapse of the viewport stores: **495** (from 1580).
- Other toolchains/flags on the natural struct form: `ido-5.3 -O2` (**1580**), `ido-7.1 -O3` (**1580**), `-signed` (**1580**), `-Wo,-force_load_store` (**1580**).
- `s16 hw = w >> 1; s16 hh = h >> 1;` or `(s16)(w >> 1)` / `(s16)(u16)(w >> 1)`: **315**.
- `(u16)(clipLeft + (w >> 1)) * 4`: **1100**; `(u16)(s16)(clipLeft + (w >> 1)) * 4`: **1100**; `(u16)clipLeft` + `(u16)(0xF0 - clipTop)`: **415** (changed `lh $v0` to `lh $t9`).
- `s16` `w`/`h` (**1450**), `s16` `cx`/`cy` (**2545**), `u16` `vscale`/`vtrans` (**1580**), `<< 1`/`<< 2` (**1580**), `w / 2` (**2335**).

## Automation and scope

- Automated as Rust-only `decomp-repair` family `narrow_store_scaled_expr_cast` (`src/modules/narrow_store_scaled_expr_cast.rs`, `RetroReversing/decomp-repair#3804`), which casts the parenthesized add/sub expression before `* 2^k` or `<< k` in narrow `s16`/`s8` stores to `(s16)`/`(s8)`, offering the combined multi-site edit first plus each single site.
- Verified with `decomprepair propose cand1_renamed.c --function setGfxWindowRect --only narrow_store_scaled_expr_cast` + `fast_judge.py`: child 0 (combined) drops the clean struct form from **1580 → 0** (single sites: 820, 425).
- Controlled evidence: single-edit `fast_judge.py` result (1580 → 0) and live app `compile_and_diff` match on `aero-fighters-assaul/func_802228FC` (renamed `setGfxWindowRect`).
