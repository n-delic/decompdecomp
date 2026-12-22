---
title: A call written in each arm of a reset, with the then arm's stores in member order (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

An N64 function of 69 instructions: a null guard, a loaded record pointer, an if/else that resets the record, a call
that passes two of its float members converted to `s32`, then a second call. The target's then arm sets the call's
`$a0` and `$a3` before its stores and jumps into the other arm's `lwc1`, so each arm had its own call and jump2 merged
their tails.

The change from the saved m2c draft (520 with `-g`; 980 under the project's flags), judged by the app's judge:

1. `M2C_FIELD` accesses as members of one record.
2. The call after the if/else written at the end of each arm.
3. The then arm's stores in member order (`f0, f4, f8, fC, f10, f12, f14`); m2c prints them as the scheduler left them.

All three give 0; steps 2 and 3 together give 0 from the typed source (520). The call copied alone is worse (1620).

Failed experiments: with the call in each arm and the m2c store order, cse folds the stored constants into the then
arm's arguments. `do { } while (0)` around the stores or the call, `while (1) { ..; break; }`, an inline helper and an
array member did not stop it (1150 to 2433). A `volatile` cast on the two reads of the then arm also judged 0, but the
store order above needs no cast.

In the library, `m2c_field_record_view`, `join_call_into_arms` and `member_store_declaration_order` are the three
steps; the last does not read the record view's `(((Rec *) p)->m) = v;` spelling yet. All of this is one function.
