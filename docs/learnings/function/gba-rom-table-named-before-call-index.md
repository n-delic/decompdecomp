---
title: a ROM table indexed by a call is named as its array, and agbcc loads its address before the call
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

A 30-instruction GBA object set-up. The target loads `ldr r6, =0x08022B42` before two calls (the second
call's result is the byte index), and reads the object pointer (`ldr r1, [r5, #0x18]`) after them.

The source change, on the m2c draft (385):

- `value = *(u8 *)(0x08022B42 + sub_b(sub_a(), 3));` (245 with the load moved): agbcc adds an integer
  constant after the calls. `value = D_08022B42[sub_b(sub_a(), 3)];` (`extern u8 D_08022B42[];`) loads the
  symbol's address into a saved register before them.
- The pointer local loaded before the calls moved below them: alone 245; the array alone 2170; both 0.

A pointer local set to `(u8 *) 0x08022B42` before the calls changes nothing (245): cse folds it back.
`constant_address_table_symbol` only takes a plain index identifier. decomp-repair rules
`thumb_rom_table_call_index_array` and `thumb_pointer_load_after_call_statement` (#4851) do both; the second
is gated on the target loading that offset after a `bl`. One function; the scores are the app's judge.
