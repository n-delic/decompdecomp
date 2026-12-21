---
title: IDO -O2 splat mis-paired %hi/%lo literal, shared loop pointer unroll, and stack local declaration order
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

## Function shape and compiler

70-instruction N64 boot entry function (`main`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), stuck at saved best score 583 across eight prior sessions.

Target assembly had four notable patterns:
1. **Splat mis-symbolized literal pair:** `lui $v1, 0x8010` (upper bound of zero-fill loop 1) followed later by `addiu $v0, $v0, 0x10` (4x-unrolled stride of zero-fill loop 2) was paired by splat into `%hi(D_80100010)` / `%lo(D_80100010)`. m2c therefore emitted an `extern` dereference for loop 1's bound and dropped loop 2's pointer increment entirely.
2. **Asymmetric 4x unrolling on two identical-size zero-fill loops:** Loop 1 (`0x800DA800`..`0x80100000`) used stride 4 (`sltu; bnez`), while Loop 2 (`0x80100000`..`0x80125800`, same byte count) was 4x-unrolled by IDO `-O2` (`addiu 0x10`, stores at `-0xC, -0x8, -0x4, -0x10`, `bne`).
3. **Hoisted end-pointer in a 16-word PI read loop:** Target put `&buf[0]` in `$s0` and `&buf[64]` in `$s2` before the loop (`addiu $s0, $sp, 0x3c; addiu $s2, $sp, 0x7c`), then compared `bne $s0, $s2`.
4. **Stack frame `0x88` with 64-byte buffer at `0x3c($sp)..0x7c($sp)`:** 12 bytes above the buffer (`0x7c..0x88`) and 12 bytes below (`0x30..0x3c`).

## Source change and measured scores (`fast_judge.py`, then app `compile_and_diff`)

- Saved best (m2c draft with bogus `D_80100010` and `var_s1` byte checks): **583**
- Clean rewrite with literal bounds (`0x800DA800`, `0x80100000`, `0x80125800`), shared `u32 *p` across both zero-fill loops, `buf[0]`/`buf[1]` byte checks, pointer-walk PI loop (`for (out = (u32 *)buf; out != (u32 *)(buf + 64); out++, addr += 4)`), and `u8 buf[64]` declared first: **1010**
  - Both zero-fill loops matched byte-for-byte immediately.
  - Pointer-walk PI loop kept `buf` in `$s2` and computed `addiu $t6, $s2, 0x40` inside the loop, rotating all subsequent `$t6..$t9` temporaries by 1.
- Switching the PI loop to an indexed loop (`for (i = 0; i < 16; i++) osPiRawReadIo(0xFFB000 + i * 4, (u32 *)&buf[i * 4]);`): **8** (only 8 stack-offset rows remained: frame `0x80` vs `0x88`, `buf` at `0x40` vs `0x3c`).
- Reordering local declarations to put 3 scalar locals before `u8 buf[64]` and 1 scalar local after (`u32 *p; u32 addr; s32 i; u8 buf[64]; u8 *bp;` with `bp = buf;` used for the byte checks): **0** (byte-identical, verified in app).

## Failed experiments that would otherwise be repeated

- **Separate pointers `p` and `p2` for the two zero-fill loops:** score jumped from **8 -> 1200**. With separate pointers, IDO `-O2` 4x-unrolled loop 1 too (`addiu $v0, $v0, 0x10; bne`), whereas reusing a single `u32 *p` across both loops kept `p` live across loop 1 and suppressed unrolling on loop 1 while still 4x-unrolling loop 2.
- **Oversizing `buf` (`u8 buf[76]`) or adding a 3-word pad array before `buf` (`s32 pad[3]; u8 buf[64];`):** frame jumped to `0x90` (`buf` at `0x44`, score **8**), because the scalar locals (`p`, `i`) were still below `buf`.
- **1- or 2-word pad before/after `buf` (`s32 pad; u8 buf[64];` / `s32 pad[2]; u8 buf[64];` / `u8 buf[64]; s32 pad;`):** hit frame `0x88` (score **4**), but `buf` landed at `0x44`, `0x40`, or `0x48` instead of `0x3c`. Moving the 3 existing scalars above `buf` (12 bytes at `0x7c..0x88`) and 1 scalar below `buf` placed `buf` at `0x3c` with frame `0x88` and zero padding variables.

## Scope of evidence

- Single-function observation on `ido-7.1 -O2 -mips2` (`main`, 70 instructions).
- Controlled within this function: each of the three structural changes (reused loop pointer, indexed PI loop, local declaration order around `buf[64]`) was isolated against the same baseline and verified with `fast_judge.py`.
