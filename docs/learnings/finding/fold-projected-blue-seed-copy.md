---
title: Decoding projected blue into its clamp halfword
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected quad decoded RGB565 blue into an unsigned halfword, copied it to a signed halfword, and then read the unsigned local for the scale calculation. A later texture decode overwrote the unsigned local before its next use.

Decoding directly into the signed clamp halfword and using it for scaling lowered the linked comparison score from 46,237 to 45,973 with SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. Both candidates emitted 11,827 instructions and used a `0x1D8` frame. The initial store, the scale reload, the saturated store, and the final reload use the target registers after this change. Their offset remains `0xA6`, compared with the target's `0x166`. The aligned instruction count with branch destinations normalized fell from 9,962 to 9,938 while the weighted score improved.

The decode masks five bits and multiplies by eight, which gives 0–248. Both halfwords represent that value identically. The successful rewrite retains all later assignments and checks that no intervening statement reads the retired copy or redefines the signed input.
