---
title: Extract green before red from an interleaved RGB565 pair
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

Two adjacent RGB565 extractions from the same packed local fell between a
green extraction and a red extraction from a second packed local. Moving
the first pair's green assignment before its red assignment reduced the
isolated linked score from 58724 to 58699. Neither assignment changes the
packed source, and both surrounding extractions kept their positions.

Moving either of the earlier three channel assignments to other positions
in the decode sequence did not improve the score. The repair offers the
adjacent swap for distinct ordinary halfword locals with the same surrounding
pattern.
