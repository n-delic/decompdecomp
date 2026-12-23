---
title: m2c's guarded walk over a pointer table is a counted for loop
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 63-instruction N64 function that starts every free effect slot (KMC GCC 2.7.2, built with `-g` like its
neighbours). The function's own profile had no `-g`; a typed rewrite under `-g` matched first try (exact judge, 0).

m2c's draft walks a table of pointers it declares as one scalar:
`i = 0; if (n != 0) { p = &D; do { x = *p; ...; i += 1; p += 1; } while (i < (u32) n); }`.
The game wrote `for (i = 0; i < n; i++)` over the table. The counted pre-test `for` keeps 8 more bytes of frame
(`addiu $sp, -0x30`, not `-0x28`), and no other spelling tried gave them.

From the draft, the rule `guarded_pointer_table_cursor_for` then the library's `volatile_access_pin`,
`pointer_byte_offset_cast`, `byte_local_widened_masked_assign`, `sum_compound_steps` and
`repeated_block_order_swap_one` reach 0 (765, 470, 225, 125, 70, 0 under `-g`).

Failed: the library without the rule stalls at 69 (only stack-offset and register rows). With every family
enabled, the chain that applies the rule first stalls at 25, so the families above were named.

One function: the rule's condition and element cast are checked on it alone.
