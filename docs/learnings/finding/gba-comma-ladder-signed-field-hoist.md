---
title: GBA m2c else-if ladder with signed halfword fields loaded inside comma conditions
kind: finding
compiler: old_agbcc
evidence: observation
date: 2026-12-23
---

A visibility test (old_agbcc -mthumb-interwork -O2) compares an object's position with a camera record's signed x and y
in an `if` / `else if` ladder. The target loads both camera fields first (two adjacent `ldrh`) and sign-extends them
(`lsls #0x10; asrs`). m2c's draft instead loaded them inside comma conditions, into `u16` temporaries given an
`(s16)` cast, so later uses zero-extended them.

Both changes are needed, measured with the judge from the saved draft-shaped source (score 830): `s16` locals read
with `*(s16 *)` and loaded before the ladder is exact (0); hoisting the loads alone 715; `s16` types alone 1060.
None of the library's families improved on 830 (151 children). Rule `comma_ladder_signed_field_hoist`
(decomp-repair #4935) makes the exact child, and only when the target has the two adjacent loads.

A typed rewrite of the same function, with one `||` condition, scored 30 (two saved registers swapped);
`or_arm_split` took it to 0.

One function; nothing here was tested on other compilers.
