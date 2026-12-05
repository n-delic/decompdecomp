---
title: SN GCC shares two guarded values at one byte store
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 switch case selects one of two byte constants. In the saved source,
an OR short-circuits the second read, whose comma expression preliminarily
assigns the high constant. The target preloads the constants on the guard
edges and sends both outcomes to one delay-slot store.

The exact source uses two nested nonzero checks to reach the high
assignment and uses the original fallback comparison to reach it from
the other edge. Every other outcome assigns the low value. The same
three reads run in the same order and the store keeps its original
address. The linked score moved from 20 to 0 under the existing profile.

Removing only an unused wide declaration on the fallback edge scored 965.
The guard rewrite linked at 0 with that declaration either present or
absent. The case's existing volatile frame object stayed in the source.
The Rust `guarded_byte_constant_store` family now also offers the
shared-store spelling for this source form. Its emitted C was replayed
independently and scored 0.
