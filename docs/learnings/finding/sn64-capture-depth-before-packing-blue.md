---
title: Capturing vertex depth before packing blue
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected triangle published the final vertex's X and Y fields,
computed a packed blue term, and then loaded and negated Z inside a
wrapped store. Capturing the raw unsigned depth in a nested scope just
before the independent blue calculation let the compiler schedule the
depth load and the negated halfword store in the target order. The
depth store kept the existing signed cast and remained in the same
source position relative to the texture stores.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked check
and the recorded app score improved from 27,143 to 27,138. Four target
instructions became exact. The stack frame remained 0x198 and the
emitted instruction count stayed at 11,844.

The `capture_vertex_depth_before_packed_blue` repair requires an
ordinary screen pointer and private scalar operands for the packed
blue assignment. This keeps the relocated depth read independent of
the only calculation it crosses.
