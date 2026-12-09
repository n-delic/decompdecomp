---
title: Transposing independent casted copy stores
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-09
---

In a 30-instruction N64 routine, several structure fields were copied to distinct
word offsets in a separate destination object. The linked diff showed two source
loads using each other's registers, with the corresponding stores using those
same registers. The values and destination offsets in the saved C were correct.

Transposing the two full assignments across one intervening copy, with each
source field still paired with its original destination offset, took the saved
source from 40 to 0 in the app's compile-and-link judge under the same profile.
This is evidence from one function. A scheduling change is consistent with the
instruction diff, but the compiler pass responsible was not isolated.

The Rust repair `cast_copy_store_swap` proposes bounded transpositions for
word copies between separately declared global arrays with disjoint
destination ranges. Its synthetic tests check the source transformation and
guard against overlapping stores, shared bases, shadowing, and intervening
control or calls.
