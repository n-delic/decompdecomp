---
title: IDO 7.1 float-to-u8 call argument uses $v0 only with void callee prototypes, s32 local staging, and u8 parameter
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-11
families: float_mask_arg_s32_local, float_mask_arg_s32_local_inline
---

## Symptom

A 127-instruction N64 UI drawing function (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) stalled at score 20 across 8 agent claims with only 4 register-only differences at two calls to an RGBA helper:

```asm
# TARGET                        | YOURS (m2c draft, score 20)
trunc.w.s $f10, $f8             | trunc.w.s $f10, $f8
mfc1      $v0, $f10             | mfc1      $a3, $f10
jal       callee                | jal       callee
andi      $a3, $v0, 0xff        | andi      $a3, $a3, 0xff
```

The m2c draft declared all callees as unprototyped `s32 fn();`, passed `(s32)(field * 255.0f) & 0xFF` directly in the first call, and staged the float field in `f32 temp_fv0;` before passing `(s32)(temp_fv0 * temp_fv0 * 255.0f) & 0xFF` in the second call.

## Source change and measured result

Each individual edit left the score unchanged at 20; combining all three closed the function to 0:

1. **Baseline (m2c draft, unprototyped `s32 fn();`, inline `(s32)(...) & 0xFF`, `f32 temp_fv0`)**: score **20** (4 regalloc rows: `mfc1 $a3` instead of `mfc1 $v0` at both calls).
2. **`void callee(u8, u8, u8, u8);` without extracting an `s32` local**: score **20** (still `mfc1 $a3` at both calls).
3. **Extracting `s32 alpha = ...; callee(0, 0xFF, 0, alpha & 0xFF);` while keeping `s32` return prototypes on preceding callees**: score **20** (the first `mfc1` moves to `$v1` instead of `$v0` because the preceding `s32`-prototyped call occupies `$v0`, and the second stays `$a3`).
4. **Declaring preceding discarded-result callees `void`, prototyping `void callee(u8, u8, u8, u8);`, and passing `s32 alpha` directly (dropping `& 0xFF`)**: score **10** (first call matches `mfc1 $v0; jal; andi $a3, $v0, 0xff`; second call still `mfc1 $a3` because `temp_fv0` is staged separately).
5. **Also inlining `temp_fv0` (`alpha = field * field * 255.0f;`) while keeping `alpha` passed directly to the `u8` parameter**: score **0, byte-identical** (verified in `fast_judge.py` and the app judge; keeping `alpha & 0xFF` with `temp_fv0` inlined stayed at **10**).

## Failed experiments that would otherwise be repeated

- `ido-5.3 -O2 -mips2`: score **810** (emits `nop; andi $t5, $a3, 0xff; jal; move $a3, $t5`).
- `ido-7.1-ncc -O2 -mips2`: score **20** (same 4 `$a3` vs `$v0` register diffs).
- Declaring `u8 alpha;` instead of `s32 alpha;` (or passing the float directly to a `u8` parameter without an `s32` cast/local): score **6580** (IDO emits the unsigned float-to-int `cfc1`/`ctc1` rounding sequence instead of `trunc.w.s`).
- Hoisting the float field into `temp_fv0` before the first call: score **255** (loads `$f0` early instead of reloading `$f4` after `mtc1`).
- Splitting into two `s32` locals (`a1`, `a2`) or block-scoped `s32 alpha`: same score as a single function-scope `s32 alpha` (10 with `temp_fv0`, 0 without).

## Evidence scope

- Controlled ablation on one 127-instruction IDO 7.1 function, corroborated by a matched sibling function in the same file that used `s32 alpha = field * 255.0f;` with the identical `trunc.w.s; mfc1 $v0; jal; andi $a3, $v0, 0xff` sequence.
- Automated in `decomp-repair` as `float_mask_arg_s32_local` / `float_mask_arg_s32_local_inline` (Rust-only), which combines discarded-result `void` prototype narrowing, narrow `u8`/`u16` callee parameter prototyping, `s32` local staging, and optional single-use float-temp inlining in one step.
