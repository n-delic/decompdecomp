---
title: A name-table lookup's counter must be a u32 where the test is bls
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function looked like: an 88-instruction Thumb function that compares each string of an offset table against a
ROM table of records (12 bytes, name pointer first) and stores the matching record's index as a byte. Compiler:
`old_agbcc -mthumb-interwork -O2`. The target ends the record loop with `cmp r5, #0x9a; bls`.

The source change and the judge's result: nested `for` loops with an `s32` outer index, `u32` record and character
counters, and an early `goto` out of the character loop on the first differing byte; the found index is kept in an
`int` as `(u8) j` and stored with `strb`. Byte-identical on the second compile.

Failed experiments that would otherwise be repeated (app's judge, one change from the exact source):
- `u8 j` for the record counter: 1770; `s32 j`: 200 (`ble` instead of `bls`); `u32 j`: 0.
- `u8 i` for the outer index: 1735.
- The character loop as m2c's `goto` form: 970; the library's `loop_weight_scope` closes it from there.

What is controlled evidence and what is one function: the counter-width scores are controlled (one change each). The
decomp-repair rule `byte_counter_unsigned_word` writes the `u8` to `u32` step. One function.
