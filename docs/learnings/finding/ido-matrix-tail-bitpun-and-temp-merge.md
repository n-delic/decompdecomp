---
title: IDO overlapping stack matrix tail locals, float-arg bit-pun casts, and duplicate temps
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

## What the function looked like

`func_802E4034` (154 instructions, `aero-fighters-assaul`, N64 IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).

The saved best (score 20) matched all 154 instructions except 20 stack-offset rows (frame `0xE8` vs target `0xD8`, `sp98` at `0x88` vs `0x98`, `sp58` at `0x48` vs `0x58`, `sp4C` at `0x3C` vs `0x4C`). Even though `sp98` was already declared as `f32 sp98[16]` (64 bytes, `0x98..0xD7`), the saved best still kept separate uninitialized tail locals `f32 spC8;` (`0xC8 = 0x98 + 0x30`) and `f32 spCC[2];` (`0xCC..0xD3 = 0x98 + 0x34..0x3B`) above `sp98` and passed them to `func_802AEE88(s32, s32, s32)` using bit-punned casts `*(s32 *)&spC8` and `*(s32 *)spCC`.

## Source change and measured result

Four combined edits closed `func_802E4034` from score 20 to score 0 (byte-identical):
1. **Fold overlapping float tail locals into the matrix:** replace `spC8` with `sp98[12]`, `spCC[0]` with `sp98[13]`, `spCC[1]` with `sp98[14]`, and delete `spC8` / `spCC[2]`.
2. **Replace `*(s32 *)&` / `*(s32 *)` bit-pun casts with `f32` prototype parameters:** change `f32 func_802AEE88(s32, s32, s32)` to `f32 func_802AEE88(s32, f32, f32)` and pass `sp98[12], sp98[13]` directly. Under MIPS O32 ABI, when arg 0 is non-float (`s32`), `f32` args 1 and 2 are still passed in `$a1`/`$a2` via `lw $a1, 0xC8($sp)` and `lw $a2, 0xCC($sp)`, without taking `&sp98[12]`. Taking `&sp98[12]` caused IDO 7.1 to switch `sp98[12]`/`sp98[13]` accesses to `$s0 + 0x30`/`0x34` instead of `$sp`-relative `0xC8($sp)`/`0xCC($sp)`.
3. **Sink leading scalar locals below `spXX` arrays:** move `f32 sp98[16]; f32 sp58[16]; f32 sp4C[3];` above the scalar declarations so IDO 7.1 places `sp98` at the top of the frame.
4. **Merge one duplicate non-overlapping m2c temporary:** merge `s32 temp_v0_4` into `s32 temp_v0_3`, reducing IDO's reserved scalar home slots by 4 bytes and shrinking the 8-byte-aligned frame from `0xE0` to `0xD8`.

Measured with `fast_judge.py` and confirmed via `compile_and_diff` (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):
- Saved best (`best.c`): **score 20** (20 stack diffs).
- Folding `spC8`/`spCC` + `f32` prototype without sinking scalars (`test2.c`): **score 40** (frame `0xE0`, `sp98` at `0x8C`).
- Also sinking scalars below `spXX` (`test3.c`): **score 40** (frame `0xE0`, all offsets +8).
- Also merging `temp_v0_4` into `temp_v0_3` (`test5.c`): **score 0 (byte-identical)**.
- Controlled A/B keeping `*(s32 *)&sp98[12]` and `func_802AEE88(s32, s32, s32)` (`test_proto.c`): **score 1140** (`0x30($s0)`/`0x34($s0)` instead of `0xC8($sp)`/`0xCC($sp)`).
- Automated in `ido_stack_matrix_merge` (`RetroReversing/decomp-repair#3229`): `decomprepair propose best.c --function func_802E4034 --only ido_stack_matrix_merge` emits 5 proposals in 1.6 ms, with proposals #2 and #3 scoring **0 (byte-identical)** under `fast_judge.py`.

## Failed experiments

- Wrapping `sp98` in a struct `typedef struct { f32 m[4][4]; } Mtx4f;` while keeping `*(s32 *)&sp98.m[3][0]`: **score 1171** (same `&` -> `$s0 + 0x30` regression).
- Merging all three non-overlapping temporary pairs (`temp_v0_3`/`4`, `temp_v0`/`_2`, `temp_v1`/`_2`) at once (`test4.c`): **score 90** (frame shrunk too far to `0xD0`, plus `$v0`/`$v1` regalloc swap).

## Scope of evidence

One function (`func_802E4034`), with controlled A/B verification of the `*(s32 *)&` vs `f32` prototype effect (1140 -> 0) and end-to-end verification through `ido_stack_matrix_merge` (20 -> 0).
