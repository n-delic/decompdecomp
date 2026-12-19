---
title: Defer a projected green copy to the clamp
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

An N64 renderer decoded an RGB565 green component into a raw
unsigned halfword and immediately copied it to the halfword used
by the draw. Only the scaled path read the raw binding again.

Decoding directly into the draw halfword and copying it into the
raw halfword immediately before the scale multiply preserved the
unscaled draw value and the scaled clamp. The decoded component
fits both unsigned halfwords.

With SN GCC 2.7.2 `sn-n64-272-0001` and
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked judge score
fell from 23,629 to 23,529. The extra `move $s0, $t8` disappeared
and the affected shift read `$s0` directly. The candidate emitted
11,853 instructions instead of 11,854. The `0x190` frame and
10,481 aligned exact target instructions were unchanged.

The linked result comes from one function. The Rust fixture
covers separate arm-local declarations with the same spelling
and rejects a raw-halfword read before the proposed copy.
