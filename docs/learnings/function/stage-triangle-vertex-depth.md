---
title: Staging the depth halfwords in a three-vertex run
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

An N64 renderer uses the same input depth load and late output halfword
store in its three-vertex and four-vertex runs. Reusing one signed word
to carry the negated depth in one three-vertex arm lowered the live
byte-judge score from 61,740 to 61,725 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

The scratch judge reproduced both scores. The candidate frame stayed at
`0x1a8`, and the function gained 13 exact aligned rows. Each input was read
before its texture and color writes, and its depth halfword was stored
just before the corresponding cursor advance.

Applying the same change to the other triangle arm alone scored 62,105.
Changing both arms together scored 62,090. This is the measured scheduling
response of one renderer on this compiler profile.
