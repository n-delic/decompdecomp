---
title: Choosing the halfword shade store after a full-width comparison
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected draw multiplied an RGB565 green channel by a fixed-point
scale, narrowed the result to a halfword and replaced values past the
limit with 255. Comparing the original signed word quotient first
and writing the narrowed result in the other branch preserves the
threshold and resulting halfword. The changed code generated a
different instruction schedule.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently
linked score improved from 36,200 to 36,129 in one N64 draw function
with the frame still at 0x1a8. Applying the same change to a different
draw path raised that candidate's score from 36,200 to 36,330.
