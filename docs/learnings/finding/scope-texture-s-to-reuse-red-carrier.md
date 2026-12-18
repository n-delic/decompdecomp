---
title: Scope texture S to reuse the signed red carrier
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-18
---

Two switch arms of an N64 renderer held a decoded RGB565 red value in
an unsigned short and a scaled texture coordinate in a signed short.
One arm used the red in an alpha calculation before packing it, and
the other applied a scaled clamp. The initial red decode fits the
signed short. The clamp retains the explicit signed view of its
input, and the color pack views the low halfword as unsigned before
shifting it.

The signed short can carry the red from its decode through the color
store if a new signed short scoped to the arm carries the texture
coordinate. Each definition and consumer moves together, keeping the
original evaluation and output order. A later layer that initializes
the shared short before reading it keeps its original definition.

Applying this to both arms lowered the linked score from 26,216 to
25,007 on one source that already had the 0x190-byte target stack
frame. Emitted instructions changed from 11,845 to 11,847. The judge
previously recorded 25,336 on a source with a 0x198-byte frame.
Applying the same rewrite to that source restored the 0x190-byte
frame and scored 25,871. The two-arm result shows that the quality of
the rewrite depends on the surrounding allocation. Exchanging the
old carriers directly on the 26,216 source scored 39,389.

Synthetic coverage checks both output forms, the unchanged later
initialization, cross-arm jumps, an additional read, a macro alias
and an escaped address. The linked scores describe one renderer.
