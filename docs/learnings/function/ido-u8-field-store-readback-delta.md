---
title: IDO 7.1 -O2 u8 field store read-back delta (addiu $t0, $t9, -1)
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

## Function and compiler

- Project: `aero-fighters-assaul`, `func_802CA05C` (28 instructions, leaf struct initializer).
- Compiler and flags: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Target assembly sets `$t9 = 5` (stored to `0x19($a0)` and `0x1A($a0)`) and computes `0x32($a0)` as `addiu $t0, $t9, -1` (= `4`) instead of materialising a fresh constant `4`.

## Source change and measured result

- Saved best (`best.c`, raw `s8 *` casts with literal `4` at `0x32`, plus two stores on one line): `fast_judge.py` score **385** (historical app score 245).
- Retyping `arg0` as a struct with `u8` byte fields and writing `arg0->f32 = arg0->f19 - 1;`: **0** (byte-identical, confirmed in app as rev `7f907b54e17999f71566`).
- Controlled ablation keeping raw casts: flipping `s8 *` -> `u8 *` and rewriting `= 4;` at `0x32` to `= *((u8 *) (((char *) arg0) + 0x19)) - 1;` (with the `0x28`/`0x2C` stores on separate lines): **0** (byte-identical).
- Rust-only `decomp-repair` family `u8_field_store_readback_delta` (RetroReversing/decomp-repair#3640): proposal #1 on `best.c` drops **385 -> 20** (the remaining 20 is the inherited two-stores-on-one-line artifact in `best.c`), and **0** on separate-line source.

## Failed experiments that would otherwise be repeated

- Struct with `s8` fields and `arg0->f32 = arg0->f19 - 1;`: score **335** (`fast_judge.py`) — IDO 7.1 `-O2` emits an extra `sb $v1, 0x19($a0); lb $t9, 0x19($a0)` reload instead of forwarding the stored constant across `s8`.
- `arg0->f1A = arg0->f19;` and `arg0->f24 = arg0->f20;` with `u8` struct fields: score **125** (13 regalloc, 2 reordered).
- Earlier Haiku attempts keeping `s8 *` with `*(s8 *)(arg0 + 0x19) - 1` (score 355, `lb` reload) or local `s8 five = 5; ... five - 1;` (score 390, constant-folded).

## Scope of evidence

- Single-function observation (`func_802CA05C`), corroborated by matched neighbour `func_802C9FBC` which uses the same `u8 *` read-back `M2C_FIELD(arg0, u8 *, 0x32) = (s8) (M2C_FIELD(arg0, u8 *, 0x19) - 1);`.
- Hypothesis (unconfirmed in proprietary IDO source): IDO 7.1 `-O2` forwards a stored small non-negative constant from a `u8` field into a later `field - 1` expression without reloading, whereas an `s8` field triggers a sign-extending `lb` reload.
