---
title: SN GCC 2.7.2 changes register allocation when native triangle color halfwords are shared across arms
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

A native triangle path decoded RGB565 into local halfwords, then packed the channels into vertex colors. Other arms in the same switch used a different pair of halfwords for the first vertex's red channel and the third vertex's green channel. Each path initialized its own channels before packing them.

Changing only the definition and use of the first red halfword to reuse the corresponding local from other arms lowered the app score from 66,575 to 66,546. Applying the same change to the third green halfword lowered it to 66,531. The frame stayed at 0x190 bytes. The first change added one instruction and the second preserved the instruction count. Register differences fell from 106 to 97 in the edited triangle path over both changes.

The linked preview measured 66,395, 66,366 and 66,351 for the same sequence. Sharing the first red halfword in both native triangle arms at once scored 66,497 in that preview. The measured changes improved this renderer and left its color spill offsets different from the target.
