---
title: Separate raw and drawn green in projected RGB565 quads
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-14
---

Three projected quad arms in an N64 renderer decoded a green RGB565
component to an unsigned halfword. The optional light scale and saturation
overwrote the same local, which the draw then packed into the vertex.

Each arm instead copied the decoded component to a local halfword
immediately after decoding. The multiply still read the raw component.
The optional scale and saturation assigned the local copy, and the draw
packed that copy. The next draw still initialized the shared raw local
before reading it.

The three-arm rewrite reduced the recorded linked-byte score from 59563
to 59394. Applying the same rewrite to one tested arm scored 61579,
so the measured improvement depends on the lifetimes across the arms.
The Rust repair is `split_projected_green_draw_channel`.
