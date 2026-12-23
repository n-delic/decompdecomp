---
title: a vector add-back after a call stages the first components in named floats (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 62-instruction quaternion product in an N64 game: a scalar part, a cross-product call, then three cross-term
sums added to the output's x, y, z. The target finishes all three sums, loads each component between them, copies
the output pointer to `$v0` and stores x, y, z through it. The autopilot draft was tried under `-O2` without `-g`
(1645); the function needs `-g`, like its matched neighbours, and returns the output pointer.

Measured with the app's judge, typed records and three sum temporaries `tx`, `ty`, `tz`:

- `out->x += tx; out->y += ty; out->z += tz;` (also through an `f32 *`, or three new `x`/`y`/`z` locals): 810,
  register rows and order.
- `field2 = out->x; field2 += tx; out->x = field2; field = out->y; field += ty; out->y = field; out->z += tz;`
  with `field` declared before `field2`: 0.

From the raw m2c draft under `-g`, `prove_chain.py --families all` also reaches 0 (`deferred_stores`, then
`void_returned_local`), so this needed only the profile choice, no new repair.

One function; why the staging moves the allocation was not read from the compiler.
