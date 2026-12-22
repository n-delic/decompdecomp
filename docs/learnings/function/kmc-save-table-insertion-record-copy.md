---
title: Four word copies from the record below a pointer are one struct copy (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 65-instruction N64 save-table insertion (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile;
no profile change). Eight parameters: three passed on to a packing callee, an unused `$a3`, then on the stack a table of
16-byte records, an index, an optional byte array and a `u8` value. For `i` from 4 down to above the index it copies
record `i - 1` to `i`, marks the copied record as a save range (a call), and copies the byte array's `i - 1` to `i` when
the array is not NULL; then it packs the new record at the index and stores the value in the byte array. The target
loads the four words into `$v0, $v1, $a0, $a1`, stores all four, then sets up the call; all nine saved registers are
taken, so the table parameter is read from its stack slot (`lw $v1, 0x48($sp)`) at both uses.

The source change, and the measured result before and after (scores, the judge used):

- Saved best (m2c's goto loop with byte cursors, seven parameters: m2c dropped the unused `$a3`, so every stack
  parameter was one slot off; the last store `*(s32 *)`): 1779 (`fast_judge.py`, the app's judge-worker).
- `prove_chain --families all` from it: `m2c_refinement` (the missing parameter) 420, `raw_store_width` (the byte
  store) 220, `run_weight_scope` (a `do { } while (0)` around the four word copies) 20, then nothing in 1500 judged
  variants. The rows at 20: only the table parameter's reload register (`$t0` for `$v1`).
- The four word copies as one record copy inside that fence: **0**. Unfenced, from 220: 420.
- Written plainly (an indexed `for (i = 4; index < i; i--)`, `table[i] = table[i - 1];` on a `struct { s32 w[4]; }`,
  `bytes[i] = bytes[i - 1];`, eight parameters): **0** at once, no fence; the app recorded the match. The same clean
  source with four word copies instead of the struct assignment: 220. The struct copy is what decides the rows:
  its four loads come before its stores and stay out of the call's argument registers (from the output; movstrsi
  expansion not read in the source).
- decomp-repair rule `previous_record_word_copy` (#4289) writes the four words as the record copy, keeping a fence;
  `word_block_copy` never fired because its offsets take no minus sign (repair request 1797930228-9179 to widen it).

Failed experiments that would otherwise be repeated:

- The record copy on m2c's cursor form without the fence: 420.
- Typing the table parameter as a pointer on the 20 source: 20, no change.
- The `-O3 -funsigned-char` profile (a closer saved attempt at 20) was never needed: the own `-O2` profile matches.

What is controlled evidence and what is one function:

One function. The rule fired on the fenced and unfenced word copies and made no child on the matched source.
