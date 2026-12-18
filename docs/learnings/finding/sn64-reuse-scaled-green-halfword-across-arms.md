---
title: Reusing an idle signed halfword for projected green
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

Two draw arms decoded RGB565 green into different signed halfword
locals. Giving one arm the other's idle local kept its scale and
saturation logic and moved the scaled commit to the target's stack
slot. The widened packing operand still uses the original unsigned
halfword interpretation.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
and recorded score improved from 27,159 to 27,143. The scaled store
became exact at stack offset 0xBE. The scale input reload, saturation
store and subsequent packing reload moved to the same offset. These
three instructions still differ in their register choices. The stack
frame remained 0x198 and the emitted instruction count stayed the same.

The `reuse_idle_scaled_green_halfword` repair requires the signed
carrier to be idle in the selected arm and initialized before use in
the other arms. It checks the decode, scale, saturation and pack uses
and preserves the explicit casts on the original read operands.
