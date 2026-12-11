---
title: SN GCC guarded lookup loop argument and latch staging
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

An N64 lookup loop first tried a buffer and then a fallback text pointer.
Both lookup calls used the address of the same global table. A successful
lookup copied the chosen text into a record. The loop advanced a byte
offset, advanced an unsigned counter and reloaded its container before
checking the trip count.

On the exact SN GCC profile, the isolated ROM judge scored the original
candidate at 340. Three source changes together scored 0.

| Source change | Applied alone | Removed from the exact candidate |
| --- | ---: | ---: |
| Pass the computed byte destination and branch-specific text directly to the copy calls | 120 | 220 |
| Hold the repeated table address in a pointer local before the loop | 280 | 60 |
| Increment the loop counter after both the byte-offset update and the container reload | 280 | 60 |
| Put counter initialization inside the guard and copy its zero into the offset | 340 | 0 |

The last change was unnecessary for the measured match. Under the original
KMC GCC 2.7.2 profile (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`), the
same original and rewritten sources scored 950 and 840. The SN GCC replay
holds the compiler profile fixed and isolates each C edit. The responsible
compiler passes remain unverified.
