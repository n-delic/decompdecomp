---
title: Staging projected blue in a coordinate halfword
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected quad keeps the unscaled second blue channel in an unsigned halfword. A signed halfword holds the third texture coordinate. The original candidate clamps blue in place and then keeps the two values live until their separate vertex stores.

Copying the decoded blue into the signed halfword before scaling, clamping there, and then decoding the coordinate into the old unsigned halfword lowered the full-function link-and-compare score from 48,001 to 47,058. Both candidates used SN64 GCC 2.7.2 as0001 with `-G0 -mips3 -O2 -mgas -meb -mhard-float` and a `0x1D8` frame. The new clamp store and output reload use the target's `0x166` stack slot and registers. The instruction count changed from 11,822 to 11,824, and the number of aligned instructions rose from 9,915 to 9,922 with branch destinations normalized.

The raw blue is in 0–248. Scaling by a signed halfword and dividing by 4096 keeps the result in the signed halfword. The initial copy also covers the branch that skips scaling. The packed color reads the unsigned representation, and the overlay keeps its own later assignments to both carriers.
