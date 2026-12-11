---
title: SN64 repeated initializers with separate base and cursor locals
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 initializer writes the same sequence of fields into three global
objects. Each sequence takes one object's base, derives a pointer into the
object, and stores that pointer in two fields. A nearby matched initializer
provided a source example with separate base and cursor locals for each object.

The inherited source scored 630. Its third destination was represented as a
scalar value used as a pointer, and it reached another object by subtracting
from a global address. The target's effective addresses established the three
distinct object bases and the offsets for their stores. The corrected C names
each destination as an array symbol and retains the original target store
sequence. With separate base and cursor locals for each object it matched
exactly. Removing nested braces from the first block still matched.

All scores below use the same linked target and SN64 GCC 2.8.1 with
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

| Local lifetimes in corrected C | Score |
| --- | ---: |
| One base and one cursor shared across all three blocks | 325 |
| One shared base, separate cursors | 500 |
| Separate bases, one shared cursor | 1385 |
| Separate bases and cursors | 0 |

The four corrected forms differ only in which local holds each value. They
preserve object addresses, pointer types, assignments and stores, so this is
an isolated source-shape comparison on one target. The inherited source
requires separate target evidence to correct its object identities. A generic
lifetime split cannot establish those identities from the C.

On the corrected shared-local control, four successive `local_split_new`
registry proposals scored 1385, 1385, 1105 and 0. They split the second
and third base definitions first, then the corresponding cursor
definitions. A search restricted to strictly improving single edits cannot
follow this sequence from 325.
