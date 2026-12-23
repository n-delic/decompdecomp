---
title: A guarded append reads its call argument before the count test (agbcc)
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 102-instruction list drawer (`old_agbcc -mthumb-interwork -O2`) appends an item twice with
`if (count <= 0x3F) { arr[count] = f(global, x, y, str); count++; }`: once with a literal string, once in a loop with a
member of a table entry.

Target shape: the call's last argument is loaded before the count test (`ldr r3,=literal` or `ldr r3,[r3,#0xc]`, then
`ldr r4,=count; ldrb; cmp #0x3f; bhi`), and the table entry is read before the colour byte stored in front of it.
An inline helper's parameters give this, and so does a plain local assigned before the `if`.

Source change and result (the app's judge), from the m2c-based saved best at 2370:

- a local for the argument before the guard, at both sites: 1855 (first site alone 2370, second alone 2175)
- with the table entry also read above the `if`/`else` colour store: 385
- then the array and table as `extern` symbols (`D_...[i]`, not `*(s32 *)(0x... + i * 4)`) and the colour store as a
  ternary: 0. The library's `fixed_address_indexed_array` and `walk_shape_chain` do these from 385 by themselves.

Failed: casts at a constant address for the array load the index before the base (`ldrb; lsls; ldr =arr` against the
target's `ldr =arr; ldrb; lsls`); no order of the helper's parameters changes it.

One function; the missing rewrite is on the repair list.
