---
title: Reuse the word-sized red shade carrier after bounded halfword writes
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-14
---

A projected arm in a large N64 renderer decoded RGB565 red twice, once for
each draw pass. It held both intermediate values in a case-local unsigned
halfword. Other switch arms used a shared word-sized local for the same
red component.

Replacing the case-local red value with the shared word while keeping the
casts on the writes moved the recorded linked-byte score from 59668 to
59626. The signed halfword read for the scale and the red-channel packing
expression stayed the same. Every use of the shared value starts after
its own initializing write in its switch arm.

The shared declaration's width mattered. Repeating the same reuse with
the shared word narrowed to an unsigned halfword scored 100347. Both
source versions keep the same halfword value at the writes. Their
compiler allocation differs.

The repair `reuse_projected_red_halfword_slot` checks the halfword writes
and the paths into their uses before it reuses the wider declaration.
