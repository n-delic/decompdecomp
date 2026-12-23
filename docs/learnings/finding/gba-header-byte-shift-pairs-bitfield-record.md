---
title: GBA header bytes m2c extracts with shift pairs are bit-fields of one record
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 38-instruction GBA leaf that unpacks an 8-byte record into an object (`old_agbcc -mthumb-interwork -O2`,
judged by the app's judge worker). The machine draft, saved at 380, read the record through byte offsets and pulled
fields out with shifts: `(x << 0x18) >> 0x1E` (signed, so `asrs`) for the two high bits of byte 1, and
`t = *(u8 *)(p + 4)` used as `(t << 0x1F) >> 0x1F` and `(t << 0x1E) >> 0x1F` for two flags.

The source change, 380 -> 0 (all three together):

- the three reads become bit-field members of a record cast over the parameter,
  `((struct { u8 pad_[N]; u8 lo_:6; u8 hi_:2; u8 tail_[3]; } *) p)->hi_`, and the draft's `t = ...;` load is gone;
- `lhs = (tmp = (s16) (X + (0x1F & byte)))` becomes `lhs = X; lhs += 0x1F & byte;`.

The decomprepair rule `arm_header_byte_fields_record` writes this as one child.

Failed or partial:

- A cast struct holding only bit-fields, with no members after them, is aligned to 4 and compiles to a word load
  (`ldr` where the target has `ldrb`): the trailing `u8 tail_[3]` is what keeps byte loads.
- The bit-fields alone score 10 (one add's operand order); the split sum alone scores 370.
- `prove_chain.py --families all --max-judged 0` from the saved 380 found no improving child.

One function, measured; the trailing-member rule is the compiler behaviour it rests on.
