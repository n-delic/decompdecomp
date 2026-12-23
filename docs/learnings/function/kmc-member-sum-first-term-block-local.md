---
title: "A sum of two words read through memory: the first term in a block local (KMC GCC 2.7.2 -g)"
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

What the function looked like: an N64 loader of 178 instructions that walks a list of 8-byte entries twice and fixes up
a table of pointers in each block it reads. gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g.

The source change, measured by the app's judge. The draft left three unset `spXX` words that a callee fills through
`&sp10`; typed as one record, with the loops as `for` loops, the source judged 15 to 10 short of exact:
- `*slot = *slot + 0x20 + entry->data;` as `{ u32 value = *slot + 0x20; *slot = value + entry->data; }` (the library's
  `constant_in_local_addend`).
- `ref = (T *) (entry->data + info.size + 0x24);` as `{ u32 data = entry->data; ref = (T *) (info.size + data + 0x24); }`
  (the rule `member_sum_first_term_block_local`): the pointer's word loads into $v1, the record's into $v0, then
  `addu $v0, $v0, $v1`. 10 -> 0.

Failed experiments: the same local declared at function level (10), a pointer-typed local (10), reusing another local
(10), `info.size + entry->data + 0x24` in one expression (20).

This is one function: an observation, not a controlled compiler experiment.
