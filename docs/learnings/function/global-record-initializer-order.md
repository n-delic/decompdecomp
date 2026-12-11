---
title: Grouping narrow global initializers changes GCC immediate order
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-11
families: global_record_initializer_order
---

An N64 routine with 538 instructions initializes channel records before a large switch. Its saved source
scored 180 with the project's GCC 2.7.2 profile and 20 after adding `-g`. Two remaining instructions
differed. The target materialized three constants in order `32`, `256`, `16`, and the compiled source
materialized them in order `16`, `256`, `32`. The memory-store instructions and destinations agreed.

The compiler dumps placed the three constants in first-use order before scheduling. CSE merged repeated
uses, and the second scheduler scanned the block backwards. The `32`, `256` and `16` materializations
became ready after their first stores at T−38, T−46 and T−51 respectively. Each had priority 1. At T−51,
the original-position tie break retained the compiled forward order. The final compiler dump showed that
order before assembly. All three materializations were native `addiu` instructions without relocations.

Moving two zero halfword stores from the same record, followed by its nonzero byte and nonzero halfword
stores, to the start of the initializer gave a linked score of 0 with `-g`. All four destinations were
disjoint nonvolatile scalars and the intervening statements contained only direct constant stores. All
values stayed the same. The app verified the exact body through a compiler experiment and saved `-g` for
that function. The Rust registry emitted the same edit, and an independent linked replay confirmed
its score of 0 against the parent score of 20 under identical flags.

Moving the byte alone scored 290. Moving the byte and nonzero halfword fixed the immediate order and
placed the byte store ahead of the two zero stores, scoring 270. Six inline argument orders and three
debug-line groupings each stayed at 20. Disabling either scheduler worsened the result. This was one
function. The repair requires a target witness for the matching store widths and resolved addresses.
