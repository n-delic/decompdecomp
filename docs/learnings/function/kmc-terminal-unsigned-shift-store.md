---
title: KMC uses a separate shift result for a terminal halfword store
kind: function
compiler: KMC GCC 2.7.2
evidence: observation
date: 2026-12-11
---

In an N64 byte-copy routine, a branch shifts a local unsigned word
right by 16, stores the resulting halfword, and returns. The fallthrough
uses the full word. The shifted local has no address escape or
subsequent use on the shift-and-return path.

All scores use KMC GCC 2.7.2 with
`-G0 -mips3 -mgp32 -mfp32 -O1 -g`.

| Store source shape | Score |
| --- | ---: |
| Destructive shift followed by a halfword store | 210 |
| Shift result in a fresh unsigned temporary | 0 |
| Shift expression directly in the halfword store | 0 |

The last two forms emit the byte-test branch with the shift in its
delay slot and the store reading the shift destination register. The
halfword conversion and later byte store are unchanged.
