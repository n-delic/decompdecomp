---
title: SN GCC disjoint block copy with an unaligned early return
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

A 40-instruction N64 routine copies a fixed-size block between adjacent
ranges derived from one base argument. The draft has an alignment
test followed by an unaligned loop that returns immediately and an
aligned loop on fallthrough. Both advance the source and destination
by 16 bytes per iteration. Subtracting the starting source displacement
from its end displacement gives the full extent, `0x2C0` bytes.
That is also the separation between the two starting addresses.

| Source shape | Score |
| --- | ---: |
| Draft with explicit aligned and unaligned loops | 7760 |
| Assign a record containing an array of bytes | 0 |
| Assign an equal-sized record requiring word alignment | 2465 |

The byte record lets the compiler emit the runtime alignment test
and paired unaligned loads and stores alongside its aligned path.
The word-aligned record emits a 16-instruction aligned copy and
omits the alignment decision and the unaligned path. Its result
is a compiler control for this case.

The common base, known extents, and complete loop bodies establish that
rewriting the forward copy as an assignment preserves the bytes for
the two disjoint ranges. The inferred destination and source objects
must each have storage for the full range. The earlier observation used
an explicit `else` and a trailing copy. Here both loops leave the
function and there is no trailing copy. [Earlier block-move evidence](../finding/m2c-block-move-loops-are-one-struct-assignment.md)
