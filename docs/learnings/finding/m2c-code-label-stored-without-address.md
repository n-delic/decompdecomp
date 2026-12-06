---
title: m2c code label stored without address
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-04
---

A GBA function of 34 instructions, `old_agbcc -mthumb-interwork -O2`, saved best at 200: m2c declares a function it
only sees an address of `extern M2C_UNK sub_X;` and stores it as `field = sub_X;`, which loads the function's first
word (one extra `ldr r0, [r0]`). `field = &sub_X;` is byte-identical (app judge, 200 -> 0).

One function. decomprepair `address_store_value_read` (family `code_label_address`) writes the `&` on stores and call
arguments of a `sub_`/`func_` label declared as a word.
