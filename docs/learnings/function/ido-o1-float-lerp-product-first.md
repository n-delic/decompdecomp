---
title: A lerp written product first gives IDO's add.s operand order
kind: function
compiler: IDO 7.1 -g3 -O1 -mips1
evidence: verified
date: 2026-12-22
---

A 348-instruction N64 camera-path interpolator (IDO 7.1 `-g3 -O1 -mips1 -G 0`): `t = frame / count`, a binary search over
key times, then 14 linear interpolations `v = a + (b - a) * t` of eye, target and roll, and a call with the results.

- Local vectors as `f32 e[3]` are addressed through `addiu $tN, $sp, 0x34` at every store: 16865. A `Vec3` record or three
  scalars store straight to `0x34($sp)`: 800 (every remaining row a float register).
- The 800: the target's `add.s $f18, $f16, $f10` has the endpoint first and the product second; `a + (b - a) * t` gives
  `add.s $f18, $f10, $f16`, and every later float register follows. `(b - a) * t + a` at all 14 sites: 0. One site alone
  690. decomp-repair rule `float_lerp_product_first` (#4364, all sites in one child); the existing `commuted_factor` offers
  one site per child only.

App's judge (fast_judge), one function. Controlled: the same source under ido-5.3 scores the same.
