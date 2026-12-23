---
title: A save-slot validator is nested records indexed through the global, not byte offsets (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 365-instruction save-slot validator of an N64 racing game, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the
project's profile). It checks a 0x2300-byte slot (`arg0 * 0x2300`) of one global buffer: a header byte and a checksum
byte over 0x58F bytes, then five 0x5DC-byte windows, each with its own checksum, 5 items of 6 bytes, 5 x 8 items of
0x18, three items of 0x13, one of 0xE8, one of 0x14 and 21 records of 8 (each item: a checksum byte, then its data).
Each check is `sum != (u8) sumSaveBytes(data, len)`, and when the `u8` repair flag is set it clears and marks the data.
The target spills five pseudos to the frame (the result byte at 0x17, the slot offset, the window base, the masked flag
and two offset givs) and replaces the window loop's counter by a pointer giv bounded by `base + 0x1D4C`. m2c's draft
read every checksum as an `M2C_UNK` word at a byte offset of the global (`lbu` in the target).

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (fast_judge, equal to the app's score), then the app's `compile_and_diff`:
- the m2c draft, as saved: 10505;
- a hand rewrite with flat offsets on `extern char saveSlotBuffers[]` and a `win` pointer local: 16922; with `extern u8`: 15941;
- records: `typedef struct { .. Win win[5]; .. } SaveSlot;` (0x2300 bytes, the windows at 0x5A0), `Win` with `Item6 a[5]`,
  `Item18 b[5][8]`, named items and `Rec8 recs[21]`, `extern SaveSlot saveSlotBuffers[];`, every access written in full
  through the global (`saveSlotBuffers[slot].win[w].a[i].sum`, `...a[i].data` passed), `for` loops: 265, at the first compile;
- the 5 x 8 loop's counters swapped so its inner counter is the variable the other item loops use (`i`), its outer one
  the spare (`j`): 0. decomp-repair `loop_role_rename` makes that step by itself (265 -> 80 -> 0 in prove_chain).

Why the records: a memory read keeps the symbol as the `%lo(sym + K)` displacement and only the index in a register
(`slot * 0x2300 + w * 0x5DC + i * 6`: the target's spilled offset givs), while a passed address takes the symbol into the
pointer giv; flat byte arithmetic on a `char[]` folds the symbol into every giv instead (hypothesis, consistent with the
target; the same as kmc-save-slot-record-typed-extern-not-cast.md).

Failed experiments that would otherwise be repeated:

- Flat byte offsets, with or without `u8`: worse than the draft (above).
- prove_chain `--families all` from the saved draft: 10505 -> 7810 in 400 judged variants, by `unaligned_word_memcpy` and
  `goto_loop_weight_fence`; no family infers the records (repair request 1797987354-e2f2, a sibling of 1797910220-1831).

What is controlled evidence and what is one function:

One function; the scores are the app's judge. The record layout comes from the target's displacements and steps; the
`loop_role_rename` step is reproduced by the library.
