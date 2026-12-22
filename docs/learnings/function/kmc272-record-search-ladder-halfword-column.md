---
title: A record search by a halfword column is a plain for loop over typed rows (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 25-instruction N64 search in a racing game, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (the project's own
profile, unchanged): it walks a table of 0x38-byte records (`lui; addiu %lo(D)` then `addiu $a0, $a0, 0x38` per
step), reads one halfword at a narrow column (`sll; sra 15` of the second argument, `lh $v0, 0($v0)`), and returns
the index or -1, with an 8-byte frame. m2c typed the table `M2C_UNK` (a word), so its sum
`*(((s32) (arg1 << 0x10) >> 0xF) + ((M2C_UNK *) base + i * 0x38))` loaded a word with a stride of 0xE0 and a column
shift of 13; a search had added a `u8 __repair_frame[8]` and `late_zero` guard around m2c's
`if (n > 0) { for (;;) { if (hit) return i; else { i += 1; if (i >= n) goto end; continue; } break; } }` ladder.
A matched sibling (`findRecordIndex`, the same table read at column 0) had matched with that ladder and the pad.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (`fast_judge.py`, the app's own), confirmed by the app's `compile_and_diff`:
- Saved best: 502 (frame 0x10, `lw`, stride 0xE0, `sra 13`).
- The row typed as halfwords and indexed by the column, `((s16 *) ((u8 *) base + i * 0x38))[(s16) arg1]`: 2. The
  byte-sum spelling `*(s16 *) (col + ((u8 *) base + i * 0x38))` was 7 (5 with the loop below): the column added first
  gives `addu $v0, $a0, $t0` where the target has the row first; swapping the sum's operands in the source changes
  nothing, the subscript does.
- With a typed record (`typedef struct { s16 v[28]; } Rec; extern Rec D[];`, `D[i].v[k] == id`, `s16 k`) and m2c's
  ladder kept: 75 (registers only); the app's local repairs and the library got that to 60 and 2 with scaffolding.
- The ladder written as `for (i = 0; i < gRecordCount; i++) { if (D[i].v[k] == id) return i; } return -1;`, no pad: 0.
  The `for`'s copied entry test gives KMC the 8-byte frame by itself; the pad only stood in for it (the `for` with
  the pad: 2, frame 0x10; the ladder without the pad: 375).

decomp-repair (RetroReversing/decomp-repair#4175): `search_ladder_return_for` (the loop, pad dropped in the same child)
and `unknown_symbol_indexed_width`'s seventh site (the halfword column). `prove_chain.py --families all` from the saved
best with both: 502 -> 2 -> 0. Both are rules; they need the app's library pin moved past that merge.

Failed experiments that would otherwise be repeated:

- `s16 i` as the counter: 2155. Copying `gRecordCount` to a local bound: 125. A walked record pointer beside the
  counter: 700. A `while` loop with the same test is 0 like the `for`.
- Keeping m2c's ladder and tuning it (loop-weight wrappers, `late_zero`, the pad): 60 and 2 at best.

What is controlled evidence and what is one function:

One function, plus its matched sibling, which the loop rule takes to the same source shape and which stays 0 without
its pad. The frame observation (a pre-test `for` loop keeps 8 frame bytes under KMC 2.7.2) agrees with the skill's
existing hypothesis; it is not traced to the compiler's source here.
