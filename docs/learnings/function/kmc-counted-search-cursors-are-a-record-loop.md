---
title: m2c's three cursors and an end pointer over a slot table are a counted for/break search over typed records (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 117-instruction N64 slot allocator, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's profile, unchanged).
It scans eight 12-byte slots for a free one, binds it to the parameter's 0x3C-byte entry (slot pointer, then eight words
0x800 apart starting from the slot's base word), marks the slot used and stops; then it calls a helper eight times. The
target's search loop has no entry test, one `lbu` of the cursor, `slt $a2, $a1` against `base + 0x60`, and three
registers stepped by 0xC: the slot cursor, a copy of it (stored as the entry's slot pointer) and a byte offset read as
`lui; addu; lw %lo(D_<base+4>)`. m2c drafted those as three cursors and a `goto` loop; the saved best (1325) had also
reused the inner word cursor for the final `= 1` store, an unfaithful program.

The source change, and the measured result before and after (scores, the judge used):

All scores by the app's judge (`fast_judge.py`, confirmed with `compile_and_diff`).
1. The loop written as the counted search it was, over two record types (1325 -> 80): `typedef struct { u8 used; u8
   pad[3]; s32 base; s32 pad2; } Slot; extern Slot S[8];` and `typedef struct { Slot *slot; s32 addr[8]; s32 rest[6]; }
   Entry; extern Entry E[];`, then `for (j = 0; j < 8; j++) { if (S[j].used == 0) { E[a].slot = &S[j]; E[a].addr[0] =
   S[j].base; for (i = 1; i < 8; i++) E[a].addr[i] = E[a].addr[i - 1] + 0x800; S[j].used = 1; break; } }`. The `slt`
   on a pointer and the three 0xC steps are loop.c's biv elimination and reduced givs of `j`; the `lw %lo(D_<base+4>)`
   is `S[j].base` through a giv loop.c did not reduce.
2. The inner loop on a counter of its own instead of the later call loop's `i` (80 -> 0): one variable for both loops
   made it a saved register (`$s0`) where the target keeps it in `$a1`, the dead end pointer's register. The app's
   draft-repair pass found this step by itself (`i_b`).

Failed experiments that would otherwise be repeated:

- The index loop with m2c's byte arithmetic kept (`S[j * 0xC]`, `*(s32 *)(D_<base+4> + j * 0xC)`, the entry table as
  `char[] + a * 0x3C + i * 4`): 1590. The record types are part of the step.
- Slot typed, entry table left as byte arithmetic: 725 (the library chains it to 370, no further).
- A pointer-walk `for (s = S; s < S + 8; s++)`: 2330 (a top test appears and the byte-offset giv is gone).
- decomp-repair main (7912155f) from the faithful m2c shape: 2560 -> 1035, from the saved best 1325 -> 585; no family
  among counted_search_break_for, symbol_record_loop, goto_stride_loop_for_break, byte_stride_goto_for_break,
  counter_companion, global_offset_records, indexed_symbol_records gives a child. Repair request 1797926795-eaed.

What is controlled evidence and what is one function:

One function; both steps byte-identical in the app. The reading of `slt` on a pointer against `base + N*S` as a counted
`j < N` loop matches request 1797919417-4483's function, a second case of the same loop.c output.
