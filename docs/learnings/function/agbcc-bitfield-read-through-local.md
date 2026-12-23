---
title: agbcc: a bit-field read through a local keeps the constant one in r8 and tests with lsls #31
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

An 82-instruction object setup: copies two one-bit fields of a definition record into an object's flag byte, tests a
third, and later sets a bit of a resolved record. The target keeps `1` in `r8` from the first insert to the last bit
set, and tests the definition's low bit with `lsls r3, r3, #31; cmp`.

Direct spellings (`o->f = d->g;`, `if (d->g)`) rematerialise the one and mask with `ands` (app judge 1820 from a typed
draft). Reading each member into a local of its promoted type first gives both: `u32 v = d->g; o->f = v;` and
`({ u32 t = d->g; t; })` as the condition (90; static inline setter and getter do the same). The last rows were
register order, closed by `do { } while (0)` around the first two statements (0).

Failed: signed one-bit fields, `== 1`, `!= 0`, `? 1 : 0` on the store (850), and a 16-bit dead test variant in the
handle resolver.

The rewrite is the library rule `arm_bitfield_value_through_temp`. One function; not a controlled compiler test.
