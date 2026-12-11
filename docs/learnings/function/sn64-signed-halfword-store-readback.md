---
title: SN64 unsigned read-back after a signed halfword store
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

In a seven-instruction N64 setter, a signed halfword argument is stored and
its low 16 bits are shifted before being added to a word read from the same
record. The target stores the halfword, masks the argument register, reads
the word, shifts, adds, and writes the result.

The following variants were linked against the same target using SN64 GCC
2.8.1 with `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

| Source change | Score |
| --- | ---: |
| Store the argument, then mask it with `0xFFFF` | 25 |
| Store the argument, then read the halfword as `(u16)*slot` | 0 |
| Keep the mask and move the shift to an in-place assignment | 60 |
| Read the halfword back and move the shift to an in-place assignment | 0 |

The read-back changes only the spelling of the unsigned value obtained
from the preceding store. It applies to an ordinary, nonvolatile
halfword and uses the same pointer with no intervening operation.
The target has no separate memory reload. The compiler may forward the
stored value into the mask, but the linked result alone establishes the
observed code shape. These are isolated comparisons for one target.
