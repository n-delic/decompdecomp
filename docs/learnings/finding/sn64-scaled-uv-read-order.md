---
title: SN GCC 2.7.2 changes scheduling when scaled texture byte reads move together
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

A renderer loaded eight consecutive bytes of a packed UV record into distinct locals and multiplied each byte by 16. The third vertex's S coordinate at offset 4 was loaded before the second vertex's pair. Moving that one assignment after the third vertex's T load changed the source order from `0,1,4,2,3,5,6,7` to `0,1,2,3,5,4,6,7`. The eight reads have one base and neither read nor modify another destination.

Two switch arms independently lowered the isolated project score from 65,399 to 65,364. In the first of those arms the diff gained three exact instruction rows while the candidate still emitted 11,789 instructions and used a 0x190-byte frame. Sorting all eight reads numerically left the score at 65,399 in both arms. Capturing the base pointer raised both scores. Applying the reordered loads together across all three corresponding arms also raised the score, to 65,464.
