---
title: A results table read as byte sums is a record table; one call per arm with the shared argument in a local; entries indexed, not walked (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's results printer (314 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own
profile; no change). Two `for` loops of four rows each read the row's entry index from a sorted list (`s32 idx[8]` in a
global record), print a name or a car label from a table (`G + mode * 0xC0 + 0x3C + entry * 0x18`: a 0x3C-byte header, then
rows of eight 0x18-byte records), and either a time word (`v >> 26` minutes, `(v << 6) >> 20` seconds, one format when the
seconds are under 10 and another otherwise) or a points byte. The saved best (3715) was m2c's byte arithmetic with a `?:` format argument, a
`<< 16` y giv and an element pointer walk.

The source change, and the measured result before and after (scores, the judge used):

All with the app's judge (`fast_judge.py`), confirmed by `compile_and_diff` (byte-identical).
- The table as a record: `typedef struct { u8 pad0; char name[10]; u8 car; u8 pad0C[8]; s8 points; u8 pad15[3]; } Rec;`
  inside `struct { u8 hdr[0x3C]; Rec rec[6][8]; ...; u32 time[8]; }` at 0x500. GCC then sums the row and record terms
  before adding the base, and keeps the header offset apart from the byte (`addiu $v0, 0x3c` before the record term,
  `addiu $a2, 1` last). On the matched source with the raw sums put back: 2230; with the record: 0. Plain casts to
  `u8 (*)[8][0x18]` stay at 600 (base added first); a byte-only record through a cast,
  `&((struct { u8 pad[0x3C]; u8 row[1][0xC0 / 0x18][0x18]; } *) G)->row[m][i][1]` (and no pad for the byte reads), is 0.
  Only the address site: 1620; only the byte reads: 610. decomp-repair rule `strided_byte_table_record` (#4433).
- The time: `min = v >> 26; sec = (v << 6) >> 20; if (sec < 10) { f(buf, A, min, sec); } else { f(buf, B, min, sec); }`.
  The `?:` format (2160) and the two calls with `v >> 26` inline (1410, or 620 with everything else matched) both miss
  the target's shift before the branch and its empty `jal` delay slot. `ternary_call_arms` makes the two calls.
- The y coordinate a plain `s32 y` stepped `y += 10` and passed to the `s16` parameter (m2c's `s1 = y << 16`,
  `(s16)(s1 >> 16)`, `s1 += 0xA0000` is what loop.c made of it): 25 -> 0 with the rest matched (`dead_local_stage` finds it).
- The entry read as `D_80153148.idx[i]` at every use, no pointer (loop 2 from `i = 4`): 790 -> 0 with the rest matched.
  With `p = idx; ... p++` the pointer and the y giv swap `$s1`/`$s2` in loop 1.

Failed experiments that would otherwise be repeated:

- `min = v >> 26;` after `sec = ...`: 1070. The local in a block (`{ u32 t = v >> 26; if ... }`), before or after `sec`:
  1070. It has to be a function-scope local assigned first (its type, `s32` or `u32`, and declaration position don't matter).
- `p = idx` moved into the `for` init or `i = 0` above `setActiveEntryIndex(1)`: 340, register rows only.
- Every `s16`/`s32` and statement-order variant of the y setup with the `?:` format: 2080-4135.
- The haiku note's swapped format strings (`sec < 10 ? D_800D6948 : D_800D6940`) were unfaithful: the target picks
  `D_800D6940` when the seconds are under 10.

What is controlled evidence and what is one function:

One function; each edit measured by taking it back out of the matched source, alone and in pairs (without y, idx, min:
25, 790, 620; y+idx 285, y+min 645, idx+min 1410, all three 905). The record-versus-cast comparison is controlled
(same source, only the address spelling changed). Repairs still to build: 1797954678-5686 (the for-loop element pointer
as `A[i]`) and 1797954678-c9f3 (the shared call-arm argument hoisted to a function-scope local).
