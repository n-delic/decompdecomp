---
title: IDO 5.3 float literal comma LHS preserves add.s operand order without extra stack slot
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-14
---

## What the function looked like

`func_802D9870` in `aero-fighters-assaul` (N64, 183 instructions). Project default is `ido-7.1 -O2`, where the saved best scored 57; under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, the same saved best scored 7 with only 3 differing instructions:
1. Stack frame `-0xe8` vs target `-0xd0` (`addiu $sp, $sp, -0xd0` / `+0xd0`), because IDO 5.3 allocates a 4-byte home stack slot for every declared scalar local even when register-allocated or unused.
2. One floating-point addition operand swap inside the 3-iteration loop: target `add.s $f16, $f20, $f10` vs ours `add.s $f16, $f10, $f20`, where `$f20` (`$fs0`) holds the hoisted constant `3.0f` and `$f10` holds `(f32) var_s2 * 3.0f`.

## The source change and measured results

Measured with the standalone `fast_judge.py` (`decomp judge-worker`, `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`) and confirmed exact (`0`) via `suggest`:

1. **Frame shrinking (7 -> 5, 3 rows -> 1 row):**
   - Moved aggregate locals `f32 sp90[16]; Vec3Block sp6C;` before the scalar locals so they sit at `0x90($sp)` and `0x6c($sp)`.
   - Dropped unused/redundant m2c scalar locals (`var_s0`, `temp_v0_2`, `temp_v0`, `temp_s1`) and replaced `extern f32 D_803439C0; temp_fs2 = D_803439C0;` with the `.rodata` float literal `875.0f` (`0x445AC000`), leaving only two scalar locals (`s32 var_s2; void *temp_s0;`).
   - Result: frame shrank from `-0xe8` to `-0xd0` with exact `0x90($sp)` and `0x6c($sp)` offsets; only `add.s $f16, $f20, $f10` vs `add.s $f16, $f10, $f20` remained (score 5).
2. **Comma-wrapped float literal LHS (5 -> 0):**
   - Changed `3.0f + (((f32) var_s2) * 3.0f)` to `(0, 3.0f) + (((f32) var_s2) * 3.0f)`.
   - Hypothesis (not confirmed in IDO source, which is proprietary): IDO 5.3's front-end (`cfe`) canonicalizes `K + expr` to `expr + K` when `K` is a bare float literal; wrapping `K` in `(0, K)` prevents `cfe` from treating the LHS as a bare literal constant so it preserves `add.s $f16, $f20, $f10`, while `uopt` still hoists `3.0f` into `$fs0` with zero extra stack slots.
   - Automated as the Rust-only `float_const_comma_lhs` family in `RetroReversing/decomp-repair#3326` (`decomprepair propose ... --only float_const_comma_lhs` emits `child[0]` scoring 5 -> 0 on `func_802D9870`).

## Failed experiments that would otherwise be repeated

- Swapping operand order directly (`(((f32) var_s2) * 3.0f) + 3.0f`, `3.0f + (3.0f * var_s2)`, `(3.0f) + ...`, `(1 ? 3.0f : 0.0f) + ...`, `3.0f + (0, ...)`): all compiled to `add.s $f16, $f10, $f20` (score 5, unchanged).
- Staging the product into a temporary `f32 t = ((f32) var_s2) * 3.0f; 3.0f + t;`: fixed `add.s $f16, $f20, $f10` (0 regalloc rows), but adding a 3rd scalar local grew the IDO 5.3 stack frame from `-0xd0` to `-0xd8` (score 5, 5 stack rows).
- Adding `register` to the 4 scalar locals: did not prevent IDO 5.3 from reserving stack slots (frame stayed `-0xd8`, score 5).
- Declaring `extern const f32 D_803439C0;` instead of `875.0f`: IDO 5.3 still did not hoist the global load across calls (score 1163).
- Reusing `var_s2` for `temp_s0` to save a scalar slot: fixed the stack frame (`-0xd0`), but forced `temp_s0` into `$s2` instead of `$s0` (score 75).

## Scope of evidence

Measured and verified on one function (`func_802D9870` in `aero-fighters-assaul`) under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. The `cfe` canonicalization explanation is a hypothesis consistent with the observed `(0, 3.0f)` vs `3.0f` and temporary-local behavior.
