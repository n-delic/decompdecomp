---
title: Storing projected depth after texture and packed colors
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected vertex stored its negated depth immediately after X and Y.
Capturing the same depth expression in an existing signed halfword let
the compiler schedule its store after the texture and packed color
halfwords, just before advancing the vertex cursor. The depth read
stayed in place. The prior vertex had already consumed the halfword,
and every other depth store fed by that local followed its own capture.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, this change lowered the
independently linked score from 35,888 to 35,883. Both candidates used
a 0x1a8 stack frame.

The `defer_projected_depth_after_color` repair checks for the preceding
vertex's depth store and cursor advance. It also checks that no other
use observes the reused local, and that the crossed payload reads
ordinary local scalars and uses a recognized halfword normalizer.
