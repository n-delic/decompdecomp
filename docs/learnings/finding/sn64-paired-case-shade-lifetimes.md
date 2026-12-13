---
title: Splitting two RGB565 shade halfwords together changes their register allocation
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

A projected-quad arm in an N64 renderer used two function-level unsigned halfwords for the red and green channels of its second output vertex. Both the scaled and unscaled paths initialized their channels before reading them. Declaring a fresh pair at the start of the arm and redirecting both paths to that pair preserved the color calculation and write order.

An isolated project judge reproduced 65,680 for the saved C and scored the paired change at 65,540 in two runs. Splitting either channel alone scored 65,680. Both builds emitted 11,789 instructions with a 0x190-byte frame. The compiler exchanged the two channels' saved-register assignments in the edited arm. The exact instruction count in the diff remained 9,522 and the target's loads and stores at 0xae and 0xb6 still differed.

Declaring the channels as a two-member record in either field order scored 108,489. A single-field record for either channel left the score at 65,540. The lower score was measured with the standalone project judge after the app became unavailable.
