---
title: SN64 indexes a pointer array with the existing loop counter
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 loop reads a pointer from a global table, follows one field, and
conditionally clears a byte in an independently stepped output record.
The target materializes the table symbol's address, loads the pointer at
offset zero, and advances the table address by one four-byte pointer on
each iteration.

All three sources were linked against the same target with SN64 GCC 2.8.1
and `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

| Source shape | Score |
| --- | ---: |
| Declare a scalar pointer and walk from its address | 80 |
| Declare the pointer array and walk its elements with a pointer | 80 |
| Use the existing zero-based counter to index the pointer array | 0 |

The first source's declaration alone cannot justify walking multiple
elements in C. The measured lifetime change starts from the second source,
with its array declaration in place. Both inductions start at zero and
increment once on the same latch, so indexing preserves the element identity
and the order of loads and stores. The comparison establishes compiler
behavior on one target.
