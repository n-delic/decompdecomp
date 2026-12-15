---
title: read byte first mirror after join
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A projected draw has two packet-setup paths. Each writes the literal
`0x98` to a private unsigned byte member and copies that member to an
unsigned 32-bit local. The first packed color store after the join reads
the local. A later overlay can assign a fresh alpha value.

Using the byte member directly in that first packed addition lowered the
linked ROM judge score from 56,128 to 55,908 with the flags above. The
initializations, copy, high-byte calculation and store remain in their
original order. The literal fits both types. No path to the changed
read modifies either copy after initialization.

The earlier Rust registry produced 17 children in
`reuse_mirrored_byte_store` on this input. None made this single-use
change. Its existing read repair starts from scalar-first mirrored
writes. The byte-first repair checks both arms and stops its proof at
the selected store, so later independent writes do not affect it.

The score change is an observation from one N64 function. Synthetic
tests cover the source rewrite and its rejection when a path can bypass
initialization, the defaults differ, or an intervening write may change
the byte.
