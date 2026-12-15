---
title: split a first-vertex texture carrier between switch arms
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

Three switch arms assigned the scaled low byte of a packed texture word
to the same signed halfword local. Each arm read it once when storing
the first vertex's T coordinate. The scaled value is between 0 and 4,080.

Using a new unsigned halfword for two adjacent arms lowered the linked
score from 53,336 to 53,316. The third arm retained the original local.
All texture stores kept their values, and the frame stayed at 0x1C8.

The repair checks that the assignments dominate the reads and that
all references belong to the detected, disjoint lifetimes. The measured
score is an observation on one renderer.
