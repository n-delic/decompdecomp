---
title: Sharing a bounded blue halfword across draw paths
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

One arm of a renderer decoded the low five bits of a color word into a block-local signed halfword. It shifted the value left by three before packing the blue and alpha output. Other arms already used a function-local signed halfword for the same channel. The first arm could initialise and read that existing halfword because it had no other uses there. The decode kept the value in 0–248, and both bindings had the same type.

With SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked-byte judge improved from 43,138 to 42,853. An independent compile reproduced the score and diff rows. Both candidates had a `0x1D8` frame, and the instruction count rose from 11,827 to 11,828. The compiler emitted separate left and arithmetic right shifts for blue packing. A later output halfword store recovered its target position while a neighbouring spill still differed.

Moving the first texture coordinate into a block-local halfword in a separate candidate left that candidate's score unchanged. Sharing the blue halfword also improved a candidate with the original `0x190` frame, from 46,709 to 46,424. Both observations come from the same function.
