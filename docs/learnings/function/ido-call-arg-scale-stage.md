---
title: IDO 5.3 two-step power-of-two call argument scaling and sequential $t-register rotation
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-21
---

## Function and compiler

`func_80233224` (`initAudioPools`, 95 instructions, N64 Aero Fighters Assault).
Previously stuck at saved best score 425 under the project's default `ido-7.1` profile (and 67 under `ido-5.3` with an extra 8-byte frame from a 4-argument `memsetBytes` prototype and m2c-style untyped casts).
Compiled with `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (per-function profile applied via `suggest`).

## Source change and measured results (`fast_judge.py` + app `suggest`)

1. Rewriting the function in idiomatic C with typed `PoolRecord` (0x1C bytes) and `PoolConfigLocal` structs, a 3-argument `memsetBytes(void *, u8, u32)`, a per-iteration `PoolRecord *rec = &gPoolRecordArray[i];` pointer, and natural `for` loops matched the `0x28` frame and every instruction up to the `gPtrListArray` allocation (`score 360` under `ido-5.3`).
2. At `gPtrListArray = allocPoolBlock(gPoolConfig.unk16 * 8);`, IDO 5.3 emitted `lhu $a0, 0x16($s0); sw $v1, 0x24($sp); sll $t4, $a0, 3; jal allocPoolBlock; move $a0, $t4` (extra `move $a0, $t4` and subsequent `$t5..$t9` off by 1).
3. Staging the load in a function-top `s32 n;` (`n = gPoolConfig.unk16; gPtrListArray = allocPoolBlock(n * 8);`) put `sll $a0, $v0, 3` into the `jal` delay slot (`360 -> 65`, 13 regalloc rows left).
4. Splitting the factor across the assignment and call (`n = gPoolConfig.unk16 * 2; gPtrListArray = allocPoolBlock(n * 4);`) moved the `lhu` into `$t4` (`65 -> 55`, 11 regalloc rows left, shifted by exactly +1 in `$t5..$t9`).
5. Splitting the factor as a two-step compound multiply (`n = gPoolConfig.unk16 * 2; n *= 4; gPtrListArray = allocPoolBlock(n);`) consumed `$t5` before coalescing `sll $a0, $t4, 3` into the delay slot, advancing IDO 5.3's sequential `$t`-register counter to `$t6` for the rest of the function (`55 -> 0`, exact byte-for-byte match).

Automated in `decomp-repair` as Rust-only family `ido_call_arg_scale_stage`.

## Failed experiments

- Inline arithmetic spellings inside the call (`gPoolConfig.unk16 << 3`, `(s32)gPoolConfig.unk16 * 8`, `(u32)gPoolConfig.unk16 * 8`, `(gPoolConfig.unk16 * 2) * 4`, `(gPoolConfig.unk16 * 4) * 2`, `8 * gPoolConfig.unk16`, `gPoolConfig.unk16 * 8U`, `allocPoolBlock(u32)`): all scored 360 (same `lhu $a0; sll $t4, $a0, 3; jal; move $a0, $t4`).
- `n = gPoolConfig.unk16 * 8; gPtrListArray = allocPoolBlock(n);`: scored 360.
- `n = gPoolConfig.unk16; n *= 2; gPtrListArray = allocPoolBlock(n * 4);`: scored 55.

## Scope

One-function observation on `ido-5.3 -O2`; the two-step scaling idiom (`count * items_per_entry` then `*= sizeof(void *)`) is natural C and generalizes to any power-of-two scaled call argument under IDO.
