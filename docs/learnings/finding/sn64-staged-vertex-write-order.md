---
title: SN GCC 2.7.2 schedules vertex halfwords around a captured depth
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

In a Nintendo 64 renderer, one vertex stores a captured depth, then writes its texture coordinates and packed colors. Reversing the adjacent texture halfword writes in C moved the T write ahead of the two color writes in the linked code. The app judge score went from 68,067 to 68,058. The target writes S before T, and the new candidate writes T before S. Reordering the two color writes in neighboring output paths raised the score.

A projected overlay vertex captures its depth early and publishes it after its color halfwords in C. The compiler had interleaved that publication between the two color writes. Putting the existing depth store in a single-iteration block placed it after both color writes as in the target, and the app score reached 68,009. An ordinary block around the same store reproduced the earlier schedule. The projected change kept the depth capture and all seven vertex writes.

The production Rust repair reproduced both candidate sources. These comparisons concern intermediate builds of one renderer on one compiler profile.
