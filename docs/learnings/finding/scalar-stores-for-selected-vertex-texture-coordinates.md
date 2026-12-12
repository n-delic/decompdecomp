---
title: Scalar stores for selected vertex texture coordinates
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: vertex_texture_scalar_stores
date: 2026-12-12
---

A vertex cursor writes two adjacent texture halfwords before it
advances to the next output vertex. With SN GCC, the spelling of
those stores affects their placement around the cursor and source
vertex reads. In the flat eight-halfword output layout, the texture
fields are signed halfwords at byte offsets 8 and 10.

Write each selected field through its aligned `s16 *` computed from
the cursor's byte address. Preserve the member assignments' values
and their order. In two base triangle runs, the scalar spelling
aligned the cursor and second source-vertex address loads at the
first emitted vertex. At the third vertex in three base quad runs,
it aligned the two texture stores and changed the scheduling of
the surrounding color extraction.

The linked-byte score on one private N64 renderer was 76,689 before
these changes and 75,706 after the two triangle and three quad edits.
The compiled function still used 11,779 instructions and a
0x190-byte frame. Applying the same spelling to both the base and
overlay runs of the first triangle reached 76,613, while editing
its base run alone reached 76,473. Rewriting every texture store
across all projected quads raised the initial score to 260,347.
