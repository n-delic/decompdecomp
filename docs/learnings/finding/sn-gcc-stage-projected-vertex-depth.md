---
title: Stage a projected vertex depth across its payload
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

An N64 renderer stored a projected vertex's negated depth before writing
its normalized first texture coordinate, second texture coordinate, and
packed colors. Other vertices in the function already used a signed
halfword local to hold depth.

Capturing depth in that local at the same point and writing it just before
the cursor advance lowered the linked score from 59035 to 59030. The
texture and color stores kept their original order. The function remained
open.

The repeated vertex depth repair now checks this payload shape, including
the scalar texture helper's body and the existing local's capture and
store pairs. The observation covers one compiler profile and one renderer.
