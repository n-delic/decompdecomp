---
title: Stores into a 2D record array indexed by two record fields: read the indexes into locals (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 52-instruction N64 boot-time table builder: a loop over a 0x14-byte record array that stores three fields into
`T[rec.type][rec.slot]`, 12-byte records in rows of 9. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge. m2c's draft, with parallel field symbols at a stepped byte offset: 1900. Typed record arrays and a
`for` loop: 3010 (every store reads both index fields again, since a store through T may alias the source). The two
fields read into `int` locals once in the loop body: 160 at `-O2`, 0 with `-g`. decomp-repair rule
`grid_store_field_indexes_locals` (#4979) makes the edit.

Failed experiments that would otherwise be repeated:

The indexes written out in each store, with and without `-g` (3170, 3010).

What is controlled evidence and what is one function:

One function.
