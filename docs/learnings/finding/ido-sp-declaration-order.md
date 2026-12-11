---
title: IDO 7.1 top-down spXX declaration order with non-spXX scalar gaps
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
families: [ido_sp_declaration_order]
---

## Case, compiler, and flags

- Compiler: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (N64).
- Symptom: A 74-instruction bounds/grid helper had a saved best at score 13 where all registers, instructions, and frame size (`0x70`) already matched, and only the 13 stack-offset rows differed: target placed `sp58[4]` at `0x58..0x64`, `sp52` at `0x52`, `sp50` at `0x50`, `sp4E` at `0x4E`, while the candidate placed `sp50/sp4E/sp52` at `0x6E/0x6C/0x6A`.

## Source change and measured result

Hypothesis (unconfirmed in IDO source, which is proprietary): under IDO 7.1 `-O2`, top-level locals are allocated top-down from the top of the local frame in declaration order, and register-kept scalar locals still reserve 4-byte stack slots in that order.

Reordering the leading declarations from:
```c
  s16 sp50;
  s16 sp4E;
  u16 sp52;
  f32 sp58[4];
  f32 hx;
  f32 hy;
  f32 t;
```
to descending `spXX` offset order with non-`spXX` scalars filling the top 8-byte gap (`0x68..0x6F`) and the 4-byte gap between `sp58[4]` (`0x58`) and `sp52` (`0x52..0x54`):
```c
  f32 hx;
  f32 hy;
  f32 sp58[4];
  f32 t;
  u16 sp52;
  s16 sp50;
  s16 sp4E;
```
dropped the score from **13 -> 0 (byte-identical)** in both `fast_judge.py` and the app's live `compile_and_diff` judge.

## Failed experiments that would otherwise be repeated

- Permuting only the `spXX` locals (`sp50`, `sp4E`, `sp52`, `sp58[4]`) while leaving register-kept temps (`hx`, `hy`, `t`) at the end scored 13, 18, or 21 because the `spXX` locals stayed anchored at the top of the frame.
- Replacing `sp58[4]` with four `f32` scalars broke the frame size (`0x68`) and scheduling (score 2407).
- Single-declaration moves (`array_declaration_depth`, `declaration_front`) cannot simultaneously sort `spXX` locals descending and split non-`spXX` scalars into both the top gap and the inter-`spXX` gap.

## Evidence scope

- One-function observation (controlled before/after on the exact same body, changing only the leading declaration order), automated as the Rust-only `ido_sp_declaration_order` family in `decomp-repair` PR #2944.
