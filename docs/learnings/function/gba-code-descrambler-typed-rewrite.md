---
title: GBA code descrambler written as plain typed C from an m2c best (4137 -> 0)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 174-instruction routine that unpacks a password-like record (bit width, data length, check length, bytes):
four counted `u8` loops over the record. old_agbcc -mthumb-interwork -O2.

The saved m2c draft sat at 4137. Plain C over `typedef struct { u8 bits, dataLen, checkLen; u8 data[64]; }` judged
2235 to 850 at once and reached 0 with `for` loops and these, each measured by reverting it from the exact source
(app judge):

- `u8 data[1]` for the trailing array: 3280. The record is then 4 bytes and member addresses come out differently.
- `code->data[i] = v >> (16 - code->bits);` without the `u8 part` local: 485 (the library finds it: `temporary_hoist`).
- `hash *= 0x1111;` for `hash += (hash << 4) + (hash << 8) + (hash << 12);`: 365
  (decomp-repair rule `nibble_repeat_multiply_shift_sum`).
- the check digit stored before `hash >>= code->bits`: 1100 (rule `masked_part_stored_after_shift`).
- the callee's `s32` result without `(u8)` casts: 350 (the library finds it: `matched_integer_prototype`).

A `goto` loop with the test at the bottom also reproduced the target's jump to the test, but cost a reload of the
length in the next loop's entry test; the plain `for` was right. The `[64]` is a stand-in: only "larger than a word"
is evidenced, not the array's real size. One function; not a controlled compiler experiment.
