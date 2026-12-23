---
title: A reset routine's m2c draft rewritten as six-byte record copies and indexed save records (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 248-instruction N64 reset routine, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. It writes a six-byte preset
byte by byte, copies it into a four-entry table (`lwl/lwr; lb; lb` then `swl/swr; sb; sb`), clears sixteen flag bytes,
and then runs a two-pass loop over 0x5DC-byte save records: a `sprintf` into a stack buffer copied into the record's
name, flag bytes and a flag word changed with a `markSaveRange` call after each, five `resetTextBuffer` calls, the preset
copied into the record, and the record's address stored into a 0x30-byte player record's pointer member. The saved
best was m2c's draft (16673), which does not compile as is (`M2C_UNALIGNED32` is m2c's undefined macro) and spells the
loop as seven induction variables (strides 0x5DC, 375 words, 0x30, 2, 1, and member-address cursors at +2, +0xC, +0x12).

The source change, and the measured result before and after (scores, the judge used):

Written once from the target with records (app judge, `fast_judge.py`, then `compile_and_diff`):
- `typedef struct { s8 c[6]; } Six;` and every unaligned word-plus-two-bytes copy as a record assignment
  (`gDefaultPresets[i] = gResetPresets;`, `rec.preset = gResetPresets;`).
- `SaveRec { u8 pad0; u8 flags; u8 name[0xA]; Six preset; u8 b12; u8 pad13; u32 bits; u8 pad18[0x5DC - 0x18]; }`,
  read as `gPendingSaveRecData[i].member` with one counter `i` (GCC rebuilds the seven induction variables itself), and
  `PlayerRec { u8 pad[0x1C]; SaveRec *rec; u8 pad20[0x10]; }` for the table whose `%lo` symbol is its pointer member.
- The flag word kept as explicit masks: `bits &= ~0x1F;` and `bits = (bits & ~0x100000) | 0x100000;`.
- First compile 30 (stack rows only, `u8 buf[20]`), then `u8 buf[16]` 0. Writing the preset bytes as `gResetPresets.c[k]`
  and the sixteen flag bytes as one `s8` array instead of m2c's per-byte symbols stayed 0.

Failed experiments that would otherwise be repeated:

- Bitfields for the flag word (`u32 bit20 : 1;` set to 1, `low5 : 5` set to 0): 905. Setting a one-bit field to 1
  compiles to `lw; or; sw` without the target's `lui 0xFFEF; ori; and`, so the source had the mask written out.
- Library steps from the draft: the word-only `unaligned_word_copy` 16673 -> 15152; the whole six-byte copy (decomp-repair
  #4852, a site added to `memcpy_word_byte_tail_record_copy`) 11472; `prove_chain --families all` from there 10078
  (cap reached). `unknown_symbol_offsets` 12313 / 11472, and every width and offset of the draft corrected by hand while
  keeping m2c's cursors 11702: the cursors themselves are the distance, only the indexed form gets near 0 (repair list
  1797999089-97a8).

What is controlled evidence and what is one function:

One function. The bitfield result (905) and the `buf[20]`/`buf[16]` frame step are controlled: one change each from a
source judged 0 (or 30). The draft scores are measured on m2c's draft and the library's children, one judge.
