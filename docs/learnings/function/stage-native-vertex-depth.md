---
title: Staging a native vertex's negated depth in a word
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

The MIPS instructions for an N64 renderer's four-vertex copy load each
input depth near its X and Y fields. They write the depth halfword after
texture and color and advance the output cursor for each vertex. The
decompiled C initially combined the load, negation, and store before
the payload.

A signed word carries the negation of the unsigned input halfword until the
output store. Taking the low halfword after negation gives the same result
for every input depth. Reusing that word for each vertex in two switch arms,
with each store before the corresponding cursor advance in C, lowered the
saved byte-judge score from 61,805 to 61,740 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

The scratch judge reproduced both scores. The first output block gained 18
exact aligned rows and the function gained 35 overall. The candidate frame
remained `0x1a8`. Capturing each signed depth in its own halfword scored
61,860, while reusing a single halfword scored 71,211. A single cursor write
for the whole group scored 97,783. The target instruction sequence confirmed
four cursor writes. The comparisons cover one renderer and compiler profile.
