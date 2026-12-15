---
title: Outline a native vertex tail through an inline helper
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

In an N64 renderer, the fourth vertex of a native quad staged its signed depth
before writing S, T, packed red/green and packed blue/alpha. The vertex cursor
advanced after the final depth store.

Moving those five stores into a static inline helper lowered the recorded
score from 59184 to 59174. The caller still reads the input coordinates and
advances the cursor. The helper takes the ordinary texture, shade and depth
scalars by value and writes the same fields in the same order. Applying the
same helper to the first vertex of that arm instead scored 61463. The function
remained open.

The repair is `outline_native_vertex_tail`. It requires the typed halfword
vertex layout and ordinary, in-scope scalar arguments. The matching score is an
observation from one renderer under the compiler profile above.
