---
title: Write a texture halfword through its scalar address after depth
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native quad's third vertex writes depth and then its T and S
texture coordinates. Changing the S member access to a scalar
halfword store at byte offset 8 preserved the stored value and
changed the scheduling of the surrounding vertex stores.

The isolated linked score decreased from 58108 to 57907. The
measured window gained one equal instruction, from 42 to 43. Both
builds emit 11805 instructions. Changing only the second vertex's
S member raised the score to 58193, so the rewrite is offered
at individual stores.
