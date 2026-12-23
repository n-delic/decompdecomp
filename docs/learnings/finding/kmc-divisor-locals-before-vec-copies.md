---
title: a divisor and its pointer read into locals before stack vector copies, the division placed between the last two (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 204-instruction N64 function that stores
a member, fills two stack f32 pairs from two records and divides a length by twice that member. The target loads the
pointer and the divisor before the first stack store and doubles the divisor after the last one.

The source change, and the measured result before and after (scores, the judge used): from
`rate = p->h->m->length / (2.0f * p->b->speed);` written ahead of the copies (595, app judge-worker) to
`motion = p->h->m; speed = p->b->speed; a[0] = ..; a[1] = ..; c[0] = ..; rate = motion->length / (2.0f * speed);
c[1] = ..;` (0, confirmed by the app).

Failed experiments that would otherwise be repeated: only the pointer local 415; only the divisor local 510;
prove_chain with all families from the 595 source stopped at 535.

What is controlled evidence and what is one function: one function; the placements were enumerated (630 orders).
