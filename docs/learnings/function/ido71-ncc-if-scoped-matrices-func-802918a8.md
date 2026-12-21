---
title: IDO 7.1 NCC if-scoped 4x4 stack matrices and combined declaration scope sink on func_802918A8 (515 -> 0)
kind: function
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
families: [declaration_scope_sink_all, array_declaration_scope_sink_all, vtable_this_adjust_int_add, raw_vtable_temp_inline]
---

## Case

`func_802918A8` (renamed `updateVehicleStartSequence`, 210 instructions, C++ virtual method slot 1 of `D_8033F140`) in `aero-fighters-assaul` (N64) stalled at historical score 515 under the project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The raw m2c draft split two 4x4 float matrices (`sp104[12]` + `sp134[3]`, `sp38[12]` + `sp68[3]`), declared four 64-byte stack matrices (`sp104`, `spBC`, `sp7C`, `sp38`) and block-local temporaries (`var_fv1`, `vtab`) at function top level, typed `func_80289DF8`'s float arguments and `randomizeVehicleJitter`'s second argument as integer hex constants, and left the `D_8033F250..D_8033F264` float literals as `extern f32` symbols.

## Source change and measured results

Measured with `fast_judge.py` and verified live via `suggest`:

1. **Merge split 4x4 matrices (`f32[16]`), restore float literals (`486.5f`, `257.0f`, `6.2831854820251465f`, `-6.2831854820251465f`, `0.017453299835324287f`, `0.06666667014360428f`) and float callee prototypes, and factor the `>= 2*PI` branch into `var_fv1` (`cand1.c`):**
   - Under `ido-7.1`: **515 -> 112** (15 float regalloc, 27 stack, 1 operand; zero missing/extra opcodes).
   - Under `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`: **112 -> 33** (all float regalloc eliminated; only 1 `addu` operand order in the vtable `this`-adjustment + uniform +8/+12 stack offsets).
2. **Integer `this`-adjustment (`(void *)((s32)*(s16 *)(...) + (s32)arg0)`, `vtable_this_adjust_int_add`) and inline `vtab` (`raw_vtable_temp_inline`) with all four matrices + `var_fv1` still at top level:**
   - Under `ido-7.1-ncc`: **33 -> 12** (12 stack-offset rows only; frame `0x148`, wrong inter-matrix gaps).
3. **Sink all four `if`-scoped matrices (`sp104`, `spBC`, `sp7C`, `sp38`) and block-local `var_fv1` into their respective `if` blocks together (`declaration_scope_sink_all`):**
   - Sinking arrays only (`array_declaration_scope_sink_all`): **12 -> 6**.
   - Sinking all 4 matrices + `var_fv1` together (`declaration_scope_sink_all`): **12 -> 0** (byte-identical, zero scaffolding, confirmed `matched; saved historical score 0` in the live app).

## Permuter gap fixed

`declaration_scope_sink_repairs` sinks only one top-level array or scalar at a time. Added Rust-only `decomp-repair` module `declaration_scope_sink_all` (`RetroReversing/decomp-repair#3801`, families `declaration_scope_sink_all` and `array_declaration_scope_sink_all`) to sink all single-block top-level arrays and non-address-taken scalars into their innermost non-loop enclosing blocks in one combined child (reproducing **12 -> 0** directly on `updateVehicleStartSequence`).

## Failed experiments

- Keeping `sp104`, `spBC`, `sp7C`, `sp38` at top level under `ido-7.1-ncc` with `volatile f32 pad1` and `void *vtab` (or `s32 idx`) gave frame `0x150` (score **28–33**, every offset +8).
- Keeping `void *vtab` declared inside the last `if` block before `sp38` pushed `sp38` down 4 bytes (`0x3C`) and grew the frame to `0x150` (score **28**); inlining `vtab` dropped the frame to exact `0x148` (score **0**).

## Evidence level

One function (`func_802918A8` / `updateVehicleStartSequence`, 210 instructions, N64), controlled before/after measurements on `fast_judge.py` (`12 -> 6 -> 0`) and verified live via `suggest`.
