---
title: SN64 shifts the byte argument in a bounded low-bit walk
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 lookup returns a pointer selected by the first set bit of an
unsigned byte. The target starts its table index at zero. Each zero
low bit advances the index and shifts the byte. On the fifth step it
returns the fallback pointer before testing the next bit.

The inherited draft's odd-input path dereferenced an uninitialized
base. The target materializes the table address and reads a pointer
element at the final index. The first faithful control already
declares the pointer array and uses it in both return paths.

All variants were linked against the same target under SN64 GCC 2.8.1
with `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

| Faithful source shape | Score |
| --- | ---: |
| Correct array accesses with the backward-goto loop | 650 |
| Natural while loop with a separate masked word carrier | 725 |
| Natural while loop shifting the original unsigned-byte parameter | 0 |
| Same byte loop with renamed parameters and plain type spellings | 0 |

Right shifts keep the carrier within the range of the original byte.
Moving the low-bit check to the loop head preserves all table choices
because the fallback still comes immediately after each increment.
The compiler comparison establishes the allocation and control-flow
effect for this one target.
