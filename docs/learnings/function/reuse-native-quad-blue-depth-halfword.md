---
title: Share a native quad blue and sibling depth halfword
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

A native quad decodes an RGB565 blue channel and writes the second
texture S from a separate signed halfword. Two projected draw paths
hold texture S in an unsigned word and publish it through a signed
halfword store. Another native draw captures the fourth vertex's
negated depth before publishing the vertex.

Narrow the projected texture word to an unsigned halfword. Use it
for the opening native quad's blue and the other native quad's fourth
depth. Reuse the former blue carrier for the opening quad's second
S. The decoded blue is at most 248. Projected S comes from an
unsigned byte scaled by 16. The captured native depth converts to
signed 16 bits before the unsigned store and back to signed 16 bits
at publication.

With SN GCC 2.7.2 (sn-n64-272-0001) and
-G0 -mips3 -O2 -mgas -meb -mhard-float, the combined edit lowered
the linked score from 22,477 to 22,467. Four opening-quad
register rows became exact and two depth rows changed from A1
to FP. The emitted instruction count stayed at 11,854. The previous
registry generated 1,081 candidates without this combined edit.
