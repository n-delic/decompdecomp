---
title: a u8 field store read back minus one, and an f32 argument staged in a register local (IDO 5.3 -O2)
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

# IDO `-O2`: `u8` field readback delta, `u8` constant-store split, `register f32` arg staging, and `ido-5.3` block-copy `$at/$t7`

Matched an 84-instruction N64 menu initializer (`resetMainMenu`) from saved score 820 (under `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) to 0 (under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`).

## What moved the score

| Step | Score (`ido-7.1 -O2`) | Score (`ido-5.3 -O2`) | Compiler effect |
| --- | ---: | ---: | --- |
| Saved best (`__repair_record_arg0`, unprototyped `playMusicTrack()`, `s8` stores) | 820 | 800 | `cvt.d.s` promotion on `f32` arg; literal `5` instead of `addiu $t1, $t0, -1`; single shared `addiu 7` |
| Prototype `u8 playMusicTrack(s32, s32, f32)` + `f32 vol = volumes[sMusicVolumeLevel]` | — | 640 | Replaces `cvt.d.s` / `lw $a2` with exact `lwc1 $f0; mfc1 $a2, $f0` (direct array arg emitted `lw $a2` instead of `lwc1`+`mfc1`) |
| `(*(u8 **)((s8 *)menu + 0x28))[4] = 7; gCurrentMusicTrack = 7;` (`u8` instead of `s8`) | 532 | 532 | Splits the shared signed constant `7` into two `addiu ..., $zero, 7` loads and aligns `$v1 = 3` |
| `*(u8 *)((s8 *)menu + 0x19) = 6; ... *(u8 *)((s8 *)menu + 0x32) = *(u8 *)((s8 *)menu + 0x19) - 1;` + `register f32 vol;` | 85 | — | `uopt` forwards the `u8` store `6` into `$t0` without reloading `lbu` and emits `addiu $t1, $t0, -1` (whereas `s8` emitted `lb` and `s8`/`s32` local folded to `5`); `register f32 vol` keeps frame at `-0x58` |
| Declare `s32 oldSpriteId;` before `f32 volumes[7];` | 80 | 45 | Moves `volumes` from `0x3c($sp)` to `0x38($sp)` |
| Declare `void applySpriteProps(...)` instead of `s32` | 70 | **0** | Frees `$v0` after `applySpriteProps` so `&volumes` uses `$v0` instead of `$v1`; switching to `ido-5.3 -O2` changes the 7-word block copy temps from `$t7/$t6` to `$at/$t7` |

## Failed / negative experiments

- `ido-7.1 -g3`: 900 (worse).
- Local array initializer `f32 volumes[7] = { 0.0f, 0.15f, 0.3f, 0.45f, 0.66f, 0.85f, 1.0f };` at function top: 5735 (copies `.data` at function entry before the early `if` instead of right before `playMusicTrack`).
- `s8` readback `*(s8 *)((s8 *)menu + 0x32) = *(s8 *)((s8 *)menu + 0x19) - 1;`: 1075 (emits `lb $t0, 0x19($a0)` instead of forwarding `6`).
- `u8`/`s32` local `c = 6; ... c - 1;`: 532 (constant-folded to `5`).

## Automation

- Added `rules/ido_u8_store_const_split.json` in `RetroReversing/decomp-repair` for the `s8` -> `u8` constant-store split when the target emits two consecutive `addiu $r, $zero, K` instructions.
- Existing Rust families `u8_field_store_readback_delta` and `float_indexed_arg_stage` returned `[]` on the saved best (`__repair_record_arg0` struct + `do { playMusicTrack(..., (&sp38[0])[idx]); } while (0)`).
