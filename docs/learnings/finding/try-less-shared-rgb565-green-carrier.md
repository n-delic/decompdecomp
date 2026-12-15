---
title: try less shared rgb565 green carrier
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

Several mutually exclusive renderer switch arms decode an RGB565 green
component to a shared unsigned halfword. A second unsigned halfword
already carries green in several other arms.

Using that second halfword for the decode and the packed color read in
one native draw arm changed the linked ROM score from 55,893 to 55,892
with the flags above. The replacement halfword has no other references
in the selected arm. Each affected arm initializes it before reading
it. The change preserves the decode, the packed addition, and the store
order.

The equivalent carrier change in a different native draw arm scored
56,172 and changed the frame from 0x1c8 to 0x1c0. The earlier registry
produced four children for the RGB565 lifetime family but did not offer
this candidate because it only favored the carrier used in more arms.

The single-point gain is an observation on one build of one function.
The repair test covers the alternative carrier and rejects an arm that
already writes it.
