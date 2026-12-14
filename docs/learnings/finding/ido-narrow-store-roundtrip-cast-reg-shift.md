---
title: IDO 7.1 narrow store signed/unsigned round-trip cast consumes two ugen temp registers ($t6 -> $t8)
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

## Symptom and compiler

On `aero-fighters-assaul` `func_802D6DC4` (55 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), both the saved best (score **10**, 2 register-only rows) and a clean typed-struct rewrite matched 53/55 instructions identically and differed only on the trailing constant byte store:

- Target: `addiu $t8, $zero, 1; sb $t8, 0xe0($a2)` (with `$t6` and `$t7` unused in the function).
- Candidate: `addiu $t6, $zero, 1; sb $t6, 0xe0($a2)`.

## Source change and measured result

Wrap the narrow halfword store of the `u16` parameter in a signed/unsigned round-trip cast `(u16)(s16)`:

```c
// Before (score 10, 2 regalloc rows: $t6 vs $t8):
arg0->unkE2 = arg1;

// After (score 0, 55/55 instructions, verified via compile_and_diff rev 61da2178eaa203795516):
arg0->unkE2 = (u16)(s16)arg1;
```

- Controlled single-edit `fast_judge.py` result on both the original saved best (`*(s16 *)((s8 *)arg0 + 0xE2) = arg1;`) and the clean struct form (`arg0->unkE2 = arg1;`): **10 → 0** (exact match).
- Confirmed byte-identical via `compile_and_diff` (revision `61da2178eaa203795516`, 55/55 instructions, no profile change).

Hypothesis (not confirmed in IDO source): casting `u16 arg1` through `(s16)` and back to `(u16)` before storing into `s16 unkE2` emits sign-extend + zero-extend nodes that consume two slots (`$t6`, `$t7`) from IDO 7.1 `ugen`'s round-robin temporary register ring before the `sh` store eliminates both redundant extensions, advancing the ring pointer so `addiu $t8, $zero, 1` lands in `$t8`. (Diagnostic confirmation: a single `& 0xFFFF` mask shifted `$t6 → $t7` at score 10, two `& 0xFFFF` masks shifted `$t6 → $t8` at score 0, and three shifted `$t6 → $t9` at score 10; `(u16)(s16)` achieves the exact +2 shift cleanly without bitmask scaffolding.)

## Failed experiments

All measured on `func_802D6DC4` with `fast_judge.py`:

- Other toolchains/flags on the clean struct form: `ido-5.3 -O2` (**10**), `ido-7.1-ncc -O2` (**10**), `ido-7.1 -O3` (**10**), `ido-7.1 -O2 -g3` (**810**), `-g` (**5670**), `-O1` (**7025**).
- `switch (arg0->unkE2)` (**1060**), separate `if`s (**825**), `s8 unkE0` (**315** — signed `1` CSEs with `v == 1` into `$v1`), `u16 unkE2` (**450**), `s16 arg1` (**240**), `s32 arg1` (**130**).
- `(s16)(u16)arg1` (**10**), `(s32)(u16)arg1` (**10**), `s8 unkE4` (**10**), `void *arg3` (**10**), nested substruct (**10**), Cfront `__this` locals (**10**), comma `(0, ...)` (**10**), `prove_chain.py` 200 children (**10**).

## Automation and scope

- Automated as Rust-only `decomp-repair` family `narrow_store_roundtrip_cast` (`src/modules/narrow_store_roundtrip_cast.rs`, `RetroReversing/decomp-repair#3339`), which rewrites narrow (8-bit / 16-bit) identifier stores `lhs = x;` to `(u16)(s16)x` / `(s16)(u16)x` (or `(u8)(s8)x` / `(s8)(u8)x`).
- Verified with `decomprepair run narrow_store_roundtrip_cast` + `fast_judge.py`: child 0 drops both pre-match `best.c` and `struct_best.c` from **10 → 0**.
