---
title: SN GCC 2.7.2 shares measured projection slots when texture locals reuse their lifetimes
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

A renderer copied a short input vector from 0x20 into 0x78($sp), calculated the rotated vector at 0x80($sp), and copied it back to 0x78. The saved camera pointer was at 0x8C($sp). Those offsets repeated in the triangle and quad paths. The target did not access the gap after the input vector.

A typed scratch record placed the real input, intermediate vectors and camera at the observed offsets. Inlining the same signed rotation calculations into that record for the triangle paths reproduced 252 position and 126 rotated-vector accesses exactly. The frame was still 0x1B8 bytes and the preview score rose from 66,187 to 70,956.

Reusing four signed halfword locals for the second and third vertices' S and T values across native, projected and overlay lifetimes restored the target frame of 0x190 bytes. The reused coordinates came from scaled byte values. The palette offset kept its original storage. The preview score fell to 65,606 and the project judge saved 65,786 from 66,367. The build emitted 11,789 instructions and the function remained open.
