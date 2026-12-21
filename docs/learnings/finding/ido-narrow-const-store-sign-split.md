---
title: IDO 7.1 NCC narrow constant-store signedness split to prevent uopt CSE
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
families: [ido_narrow_const_store_sign_split, ido_store_pair_compound_block]
---

## Case

`func_8031F520` in `aero-fighters-assaul` (68 instructions, N64 C++ base constructor called by `func_8031F81C`, originally tracked under the project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).

The saved best (score **370**) had three remaining issues:
1. Under `ido-7.1` (`cfe`), `1.0f * ((0, 100.0f))` swapped `lui $at, 0x3f80` and `lui $at, 0x42c8` (2 operand diffs); switching to `ido-7.1-ncc` (the same C++ TU compiler as matched caller `func_8031F81C`) fixed the float load order (**370 -> 350**).
2. Both `*(s8 *)((char *)arg0 + 0x74) = 1;` and `*(s16 *)((char *)arg0 + 0xA6) = 1;` were signed narrow stores of constant `1`. IDO `uopt` CSE'd the constant `1` into a single `addiu $v0, $zero, 1`, dropping the second `addiu` and preventing `{ *(s16 *)(arg0 + 0x9C) = 0xFFF; *(s16 *)(arg0 + 0xA6) = 1; }` from flipping its `sh` store order.
3. The `0xC6` float-multiply store sat at the bottom of the block, allocating `mfc1 $t3` after `0x74`/`0x9C`/`0xA6` instead of `mfc1 $t0` before them.

## Source change and measured result

Measured with `fast_judge.py` and verified byte-identical (`score 0`) in the running app via `suggest`:

1. Switch compiler to `ido-7.1-ncc` (same flags): **370 -> 350**.
2. Order `0xD4 = 0; 0xD6 = 0; 0xE8 = 0; 0x74 = 1;`, wrap `{ *(s16 *)(arg0 + 0x9C) = 0xFFF; *(s16 *)(arg0 + 0xA6) = 1; }`, and retype `0x74` from `s8` to `u8` (`*(u8 *)((char *)arg0 + 0x74) = 1;`):
   - Hypothesis (unconfirmed in proprietary IDO source): IDO `uopt` CSEs small positive integer constants across narrow stores of the same signedness (`s8` + `s16`, or `u8` + `u16`), whereas giving one store the opposite signedness (`u8` + `s16`, or `s8` + `u16`) is value-preserving for `1..=127` / `1..=32767` and splits the CSE into two separate `addiu` instructions, allowing the `{ 0x9C; 0xA6; }` compound block to swap its `sh` emission order: **530 -> 40** (only 8 register diffs remaining).
3. Move `*(s16 *)((char *)arg0 + 0xC6) = (s16)((s32)(1.0f * ((0, 100.0f))));` directly after `0xD8 = 0xC8` (before `0xD4`/`0xD6`/`0xE8`/`0x74`): `mfc1` takes `$t0` ahead of `$t1`/`$t2`/`$t3` while `as1` still schedules `sh $t0, 0xC6($s0)` into the `jal func_8031F684` delay slot: **40 -> 0** (byte-identical, 68/68 instructions).

## Failed experiments

Controlled signedness grid on `t1.c` under `ido-7.1-ncc` (`fast_judge.py`):
- `s8` (`0x74`) + `s16` (`0xA6`) with `1` or `1U`: **530** (CSE'd into one `addiu $v0, $zero, 1`).
- `u8` (`0x74`) + `u16` (`0xA6`) with `1` or `1U`: **1190** (CSE'd again).
- `u8` (`0x74`) + `s16` (`0xA6`) or `s8` (`0x74`) + `u16` (`0xA6`): **40** (split into two `addiu`s).
- Under `ido-7.1` (`cfe`), the final `pos_26.c` scored **20** (only the `0x3f80` / `0x42c8` float load swap).

## Automation and scope

- Implemented as Rust-only `decomp-repair` family `ido_narrow_const_store_sign_split` (PR RetroReversing/decomp-repair#3751), verified to emit both the `u8` and `u16` split children on `func_8031F520`'s score-530 seed (`530 -> 40`).
- Single-function verified finding on `aero-fighters-assaul/func_8031F520` (`ido-7.1-ncc -O2`).
