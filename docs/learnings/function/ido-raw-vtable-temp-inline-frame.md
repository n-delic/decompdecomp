---
title: IDO 7.1 raw-offset vtable pointer local inflates stack frame by 8 bytes
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

## What the function looked like

- Project / function: `aero-fighters-assaul` `func_8030D354` (179 instructions, N64, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
- Saved best (score 236) was an expanded m2c draft with `f32 sp2C;` (scalar instead of a 4x4 matrix `f32 sp2C[16]`), `{ long long phantom_wide = arg1; }`, `(*(&arg1))` instead of `switch (arg1)`, and 12 m2c pointer/temp locals (`sp24`, `sp20`, `temp_a0..4`, `temp_v0_2..5`, `temp_v1`, `k_5p0`, `temp`).
- Because `cfront_vtable_entry_call` only matches `M2C_FIELD(...)` syntax, the four expanded raw-offset vtable calls (`temp_v0_N = (*(s32 **)((s8 *)arg0 + OFF));`) were never inlined.

## The source change and measured results

Measured with `fast_judge.py` and confirmed with `compile_and_diff` (app judge, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):

1. Saved best (`best.c`): score **236** (swapped `0x14`/`0x15` arms, `sp2C` at `0x68` instead of `0x2C`, `$t` register shift from `temp = *(s32 *)(arg0 + 4)`).
2. Clean rewrite (`cand1.c`: `f32 sp2C[16]`, `switch (arg1)` with cases `0x14`/`0x15`, no `phantom_wide`/`sp24`/`sp20`/`temp_*`, but keeping a single reused `void *vt;` for the four vtable calls): score **41** — 100% instruction, register, and order match, differing only by an 8-byte oversized stack frame (`-0x80` vs target `-0x78`).
3. Inlining `void *vt;` directly into the four vtable calls (`cand2.c`, reproduced automatically by `decomp-repair` `raw_vtable_temp_inline`, RetroReversing/decomp-repair#3639): score **0** (byte-identical, revision `ed4f4afa6375261f9eea`).

## Failed experiments that would otherwise be repeated

- Widening `f32 sp2C;` to `f32 sp2C[16];` while keeping the m2c temporaries and `phantom_wide` regressed the score from 236 to 262 (`-0x98` frame vs `-0x78`).
- Reordering local declarations with `sp2C[16]` kept the frame at `-0x98` (score 1952 in earlier attempts) because the excess stack came from declared scalar/pointer temporaries, not declaration order.

## Controlled evidence vs single-function observation

- Controlled pair on one function (`func_8030D354`): removing the single register-allocated `void *vt;` local and inlining its four vtable loads moves `41 -> 0` (frame `-0x80 -> -0x78`).
- Hypothesis (unconfirmed in proprietary IDO source): under IDO 7.1 `-O2`, every declared local reserves a 4-byte stack home even when never spilled, so eliminating redundant vtable pointer temporaries (both m2c per-call temps and a single reused `void *vt;`) shrinks the frame directly.
- Automated as Rust-only `decomp-repair` family `raw_vtable_temp_inline` (RetroReversing/decomp-repair#3639).
