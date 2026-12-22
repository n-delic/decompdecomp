---
title: a byte offset zeroed inside the count guard and stepped beside the counter is loop.c's giv; write the offset from the counter (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-22
---

A 65-instruction N64 walk that patches a character into every name of length 11 (two tables of 0x22C-byte records),
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`. The saved best was m2c's `n = 0; if (count != 0) { off = 0; do { ..
n += 1; off += 0x22C; } while (n < count); }`: 394 under the project's flags, 74 with `-g` added. The target zeroes
the offset after loop.c's hoisted constant (`addiu $s4, $zero, 0xB; addu $s0, $zero, $zero`), the mark of an offset
the compiler made itself.

- `off = n * 0x22C;` at the top of the body, the start and step dropped: 74 -> 14.
- the guarded do/while as `for (n = 0; n < count; n++)`: 14 -> 0.

decomp-repair rule `do_while_stepped_offset_product` (#4548) writes the first step; `counted_for_loop` the second.
Unfaithful or worse on the way: the globals redeclared as typed records without also making the loop a `for` (900 and
up). One function; the rule was checked by the exact judge on it only.
