---
title: Expanding a fixed-point clamp into halfword writes
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A renderer called a pure inline helper that divided a signed product by 4,096, selected 255 when the full quotient was at least 256, and returned the selected value as a halfword. Expanding the call into a scoped quotient and writing the destination in each arm preserves the full-width comparison and both possible output values.

With SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score improved from 43,409 to 43,331. The frame stayed at `0x1D8` and the emitted instruction count increased from 11,827 to 11,829. Several loads and multiplies immediately before the edited clamp recovered the target register, as did two constant loads on the preceding clamp paths. The edited clamp itself still kept its result in a register where the target used a halfword stack slot. The full alignment counted fewer opcode mismatches and more register mismatches.
