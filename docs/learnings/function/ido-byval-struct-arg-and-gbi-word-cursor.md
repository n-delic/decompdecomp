---
title: IDO 5.3 by-value 64-byte struct argument and staged-temp GBI word cursor
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

## Function and symptom

125-instruction N64 display-list frame-begin helper (`func_80220340`, `aero-fighters-assaul`), stuck at score 411 under `ido-7.1 -O2` (325 under `ido-5.3 -O2`, matching its 3 nearest deciding neighbours).

The saved best declared two 64-byte `Blk` locals (`Blk sp; Blk sp58;`), copied `sp = sp58;`, and called `func_802207E8(sp.w[0], sp.w[1], sp.w[2], sp.w[3])`, giving a `0xB0` frame with `$ra` at `0x14($sp)`. The target had a `0xA0` frame with `$ra` at `0x44($sp)` and copied `sp58` directly to `$sp` (`or $t4, $sp, $zero`) before loading `$a0..$a3` from `0x0($sp)..0xC($sp)` — the MIPS O32 ABI sequence for passing a 64-byte struct **by value** (`func_802207E8(sp58)`), which allocates `0x40` bytes of outgoing argument space at `0x0($sp)` and places `$ra` above it at `0x44($sp)`.

Second, two consecutive display-list commands were written through `s32 *gDisplayListPtr` (`p = gDisplayListPtr; gDisplayListPtr = p + 2; ...`) with a stray `&gDisplayListPtr` staging local (`temp = &gDisplayListPtr; temp = osVirtualToPhysical(gCurFrameBufferAddr, temp); q[1] = temp;`).

## Measured progression (`fast_judge.py` under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`)

1. Saved best: **325** (411 under `ido-7.1 -O2`).
2. `byval_struct_call_arg` (pass `sp58` by value to `func_802207E8(Blk)`, dropping `Blk sp` and `sp = sp58`, hoisting `typedef struct { s32 w[16]; } Blk;` above the callee prototype): **38** (212 under `ido-7.1 -O2`).
3. `gbi_word_cursor_block` (retype `gDisplayListPtr` to 8-byte `Gfx *` with block-scoped `Gfx *_g = gDisplayListPtr++`, folding the staged-temp `w1` and stripping the stray `&gDisplayListPtr` arg): **2** (only 2 stack-offset rows remaining for `sp58`).
4. Declare scalar locals `s32 i; s32 off;` before `Blk sp58;` (placing `sp58` at `0x58($sp)` instead of `0x60($sp)`): **0** (byte-identical; applied via `suggest` under `ido-5.3 -O2`).

## Why the permuter missed it and the fix landed

- `byval_struct_call_arg` (`staged_struct_copy_variants`) already handled `sp = sp58; callee(sp.w[0..3])`, but rewrote the callee prototype at the top of the file to `Blk` while leaving `typedef struct { ... } Blk;` below it, causing a parse failure.
- `gbi_word_cursor_block` did not recognize a staged-temp `w1` (`tmp = &G; tmp = call(..., tmp); q[1] = tmp;`) or strip `&G` from multi-argument calls.
- Both fixes were merged in `RetroReversing/decomp-repair#3770` (`byval_struct_call_arg` typedef hoisting + `gbi_word_cursor_block` staged-temp `w1` and multi-arg `&G` stripping), verified with `cargo test --release` and `decomprepair run` + `fast_judge.py` (325 -> 38 -> 2).

## Failed experiments

- Reordering `Blk sp`, `Blk sp58`, and scalar declarations while keeping the 4-word call signature could never reduce the `0xB0` frame to `0xA0` or move `$ra` from `0x14($sp)` to `0x44($sp)`.
- Rewriting the `off`-indexed loop as `for (i = 0; i < gPendingListCount; i++)` with only one scalar local `i` before `Blk sp58` left `sp58` at `0x5C($sp)` (score 4) instead of `0x58($sp)`.

## Scope

Single-function observation on `func_80220340`; the `byval_struct_call_arg` typedef-hoist bug and `gbi_word_cursor_block` staged-temp `w1` pattern are general across N64 IDO functions with file-top prototypes and GBI display-list macros.
