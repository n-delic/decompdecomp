---
title: IDO 7.1 float literals plus dead f32 local reuse for call-argument subexpressions
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

### What the function looked like

`func_803015A8` in `aero-fighters-assaul` (119 instructions, N64, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
The saved best (score 40) had 8 float register differences (`$f2` vs `$f18` for `0.5f`, `$f18`/`$f6` vs `$f6`/`$f0` in the `D_80344FB4 - var_fv0^3` call argument, and `$f18` vs `$f0` on the second `0x32AC` float load before `func_802AFFF8`) and relied on `if (1) { } if (1) { } if (1) { }` scaffolding around `D_80344FB0` while only `D_80344FAC` had been replaced with a float literal (`0.0025f`).

### The source change and measured result

All scores measured with `fast_judge.py` and confirmed byte-identical (`score 0`) via `setup.py try` (`compile_and_diff`):

1. **Replace the remaining rodata `extern f32` symbols (`D_80344FB0` = `0.005f`, `D_80344FB4` = `0.9959f`, `D_80344FB8` = `599.0f`) with float literals and strip `if (1) { }`** (`40 -> 65`):
   - Matched the entire top clamp cascade (`sp3C < 200.0f` / `sp3C < 400.0f`) byte-for-byte, putting `400.0f` in `$f16` and `0.5f` in `$f18` without any `if (1) {}` scaffolding.
   - Left 13 register-only diffs in the two downstream calls and the final `599.0f` compare.
2. **Stage the self-product subexpression `(var_fv0 * var_fv0) * var_fv0` back into `var_fv0` before `func_8021CEF8`** (`65 -> 30`):
   - `var_fv0 = (var_fv0 * var_fv0) * var_fv0; func_8021CEF8(4, 3, (f64)(0.9959f - var_fv0), 0);`
   - Lets IDO overwrite `$f0` (`mul.s $f0, $f4, $f0`) and allocate `$f6` for `0.9959f`, `$f8` for `sub.s`, and `$f10` for `cvt.d.s`.
3. **Stage the inline `0x32AC` float load back into the dead `var_fv0` local before `func_802AFFF8`** (`30 -> 0`):
   - `var_fv0 = *((f32 *)((*((s8 **)(((s8 *)arg0_in) + 0x14))) + 0x32AC)); func_802AFFF8(*((void **)(((s8 *)arg0_in) + 0x14)), var_fv0 + 240.0f);`
   - Reuses `$f0` without declaring a fresh local (which would grow the IDO stack frame from `0x48` to `0x50`), restores `$f6`/`$f8` in that block, and rotates the downstream `599.0f` load into `$f10`.

Implemented as the Rust-only `decomp-repair` family `f32_call_arg_local_reuse` (`RetroReversing/decomp-repair#3293`), which emits each call-site stage individually (`65 -> 30`, `65 -> 60`) and their combined child (`65 -> 0`).

### Failed experiments

- Keeping `D_80344FB0` as `extern f32` and staging `var_fv0 = (var_fv0 * var_fv0) * var_fv0`: regressed `40 -> 90` because `D_80344FB0` as an extern disturbed `$f18`/`$f2` allocation in the clamp block.
- Declaring a fresh `f32` local for the `0x32AC` load: grew the stack frame `0x48 -> 0x50` (`40 -> 52`).
- Switching compiler/flags (`ido-5.3 -O2`: 40, `ido-7.1-ncc -O2`: 72, `-g3`: 825, `-O3`: 2150): confirmed `ido-7.1 -O2 -mips2`.
- Re-associating `var_fv0 * (var_fv0 * var_fv0)` or changing callee return types (`s32` -> `void`) alone: compiled identically on the pre-staged source (`40`).

### Scope of evidence

One function (`func_803015A8` in `aero-fighters-assaul`) with controlled single-edit and combined measurements (`65 -> 30 -> 0` and `65 -> 60 -> 0`). Hypothesis on IDO `uopt`/`cg`: anonymous subexpressions inside call arguments do not reuse a dead local's float register (`$f0`), whereas explicitly reassigning the dead non-address-taken `f32` local right before the call keeps the frame size unchanged and lets `cg` reuse `$f0` and align downstream rotating float temporaries.
