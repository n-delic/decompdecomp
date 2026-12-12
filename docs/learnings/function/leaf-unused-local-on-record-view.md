---
title: leaf unused local on record view
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags: a 21-instruction leaf that walks a record
array and masks one field. The target opens and closes an 8-byte frame it never stores to (`addiu $sp, $sp, -8` /
`addiu $sp, $sp, 8`). m2c's draft reads untyped fields through a `void *` (`M2C_FIELD`).

The source change, and the measured result before and after (scores, the judge used): app's judge. Raw draft 520; raw
draft plus `u8 __repair_frame[8];` (`unused_frame_local`) 320; `m2c_field_record_view` 210; record view plus the unused
local 0. Autopilot's draft stage judged the first three and not the fourth, because the cheap families only ran on the
raw draft. `cheap_draft_repairs` now also adds the local to the record view.

Failed experiments that would otherwise be repeated: none; `prove_chain.py --families all` from the 210 source reached
0 in one `unused_frame_local` step, so the library needs no new family.

What is controlled evidence and what is one function: one function. The test `tests/test_cheap_draft_repairs.py`
asserts the combined candidate. The unused array is scaffolding for whatever local the original declared.
