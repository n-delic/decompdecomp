---
title: A cursor stepped in pairs beside the counter is the table indexed by the counter, the pair's step after its reads
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

A 256-instruction N64 collision function walks a mesh's faces and, for each, the segments of a polygon: when a flag
is set it chains the points (`seg[0] = seg[1]; seg[1] = pt;`), otherwise it takes them two at a time. The machine
draft scored 7954. A plain rewrite with `Query`/`Mesh`/`Face` structs scored 1449; the 0x100 arm written first and a
separate `start` index local (the target copies it into the loop's register) gave 485; declaring `pts, pos, count,
verts, mesh` first (GCC 2.7.2 hands out spill slots in pseudo order, so the declaration order is the slot order) and
holding `&q->pos` in a local gave 60.

The last 60 was one row: the target loads the point cursor after the inner loop's entry test (`blez` with `i = 0` in
its slot), the candidate loaded it before (in the slot). The candidate walked a cursor
`for (i = 0, p = pts; i < count; i++, p++)` with `i++; seg[0] = p[0]; seg[1] = p[1]; p++;` in the pair arm. Loop.c
makes its own pointer from `pts[i]` and sets it up in the preheader, after the test, so writing
`seg[0] = pts[i]; seg[1] = pts[i + 1]; i++;` (no cursor) scored 0 in fast_judge and in the app (linked bytes identical).

Failed: the same index form with the pair's `i++` first (`i++; seg[0] = pts[i - 1]; seg[1] = pts[i];`) scored 2020;
`p = pts;` before a `for (i = 0; ...)`, `for (p = pts, i = 0; ...)` and a `while` form all stayed at 60. `prove_chain
--families all` from the 60 seed found nothing in its 400 judged children.

decomp-repair's `paired_cursor_index` family now writes both spellings (pair step moved after its reads, and the
literal one with lagged indexes); from the 60 seed its first child judged 0. One function; the spill-slot order from
declaration order is a known GCC 2.7.2 behaviour (`spilled_invariant_repairs`).
