---
title: Reusing a staged RGB565 blue temporary across switch arms
kind: function
compiler: SN64 GCC 2.7.2 build 0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
families: reuse_staged_rgb565_blue
date: 2026-12-14
---

Two adjacent switch arms in an N64 renderer masked the blue channel out
of separate RGB565 words, then multiplied the result by eight and stored it
in the same shade carrier. Each signed word temporary had exactly one
assignment and one immediate read. Neither value left its arm.

Keeping one temporary for both arms moved the ROM judge score from 64,111
to 64,078. Reusing either arm's declaration gave the same score. The same
edit moved a candidate with the target stack frame from 64,389 to 64,356.

Reusing two other signed word temporaries with it scored 64,098.
Reusing all the corresponding halfword temporaries in the two arms scored
higher than 80,000. These results measure the register allocation and
instruction scheduling of one renderer.
