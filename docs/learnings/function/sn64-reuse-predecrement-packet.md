---
title: SN64 reuse of the captured packet before a cursor decrement
kind: function
compiler: SN64 GCC 2.7.2
evidence: observation
date: 2026-12-12
---

In an N64 renderer, four triangle paths capture a two-word packet, move
a private cursor back by one packet, write both packet words, and publish
the captured address. The starting source reconstructed the address by
adding one packet to the decremented cursor after the stores.

Reusing the captured pointer for publication preserved both stores and
their order. The exact linked judge score improved from 135,754 to
135,114 with `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.
The compiler omitted the extra address calculation in the four affected
paths. The Rust repair's registry reproduced the measured candidate
from the starting source.

Capturing the remaining packet count earlier scored 135,754 by itself
and 135,114 with the pointer change. Delaying publication of the local
cursor scored 137,774. Capturing the bucket address earlier scored
141,494. All comparisons were on the same private function. The Rust
unit tests exercise the source rewrite and its address-taken cursor
guard on synthetic inputs.
