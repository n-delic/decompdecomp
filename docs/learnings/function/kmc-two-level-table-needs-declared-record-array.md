---
title: kmc two level table needs declared record array
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

A 17-instruction float getter: an unsigned level clamped to 4 (`sltiu`/`beql`), a 56-byte row (`sll 3; subu; sll 3`)
of a table by the first argument, the level scaled by 4 (`sll 2`), one `lwc1`, `add.s` with a constant.

The source is a declared array of records and a plain subscript: `typedef struct { f32 v[14]; } R; extern R D[];`,
`return D[row].v[level] + 4.0f;` (judge 0). The saved best had `extern char D[];` and
`base = row * 0x38 + (u32)D; return *(f32 *)(base + level * 4) + 4.0f;` (210: the symbol in `$v1` instead of the dead
`$a0`, and `addu` before the level's `sll`).

Failed, so not to be repeated: every byte-arithmetic spelling (460-670), casts that keep `extern char D[]`
(`((R *) D)[row].v[level]`, `(*(R (*)[]) D)...`, `((f32 (*)[14]) D)[row][level]`, a local `R *t = D`: 460-610), and
a two-dimensional `extern f32 D[][14]` (610). The record must be in the declaration. A clamped copy of the parameter
(`u32 level = arg;`) scores the same as writing the parameter.

One function; the eight decomp-repair families tried made no child (queued as a `table_record_subscripts` extension).
