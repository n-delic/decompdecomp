---
title: a two-sided clamp through one local and a read through the derived pointer (KMC GCC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

A 114-instruction N64 boat racing function: a vector a callee fills, clamped to limits from a tuning record, then scaled. The target saves `$f20` and the neighbours are built with `-g`.

From the saved draft under `-O2 -g` (1151, app judge):

- the existing families `m2c_temps_written_in_place` and `stack_array_extent` reach 310 (the callee writes three floats into a `f32 [2]`);
- `if ((x < v) || (v = hi, (v < x))) { x = v; }` as `if (x < lo) { x = lo; } else if (hi < x) { x = hi; }`: 310 to 150;
- `*(f32 *)((s8 *)q + 0x14)` in the last read as `*(f32 *)((s8 *)p)`, where `p = (s8 *)q + 0x14;`: 150 to 0.

The two last steps are now decomp-repair rules `clamp_or_comma_bound_if_chain` and `offset_read_through_derived_pointer` (decomp-repair #5073).

Evidence is one function; nothing else was measured.
