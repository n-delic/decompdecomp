---
title: Capturing raw triangle depth before writing packed colors
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-18
---

A MIPS N64 renderer copied a triangle's third screen vertex to an output record. Its original candidate negated and stored depth between the texture and packed color writes. The profile was `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

Capturing the unsigned screen depth before the texture writes and deferring negation and publication until after both packed colors lowered the linked score from 25,446 to 25,346. Five instruction rows became exact, including the depth load and negation, and one stopped matching. The frame stayed at 0x198 bytes. An independent compile and link reproduced every recorded row.

Deferring the depth store alone raised the score to 25,681 on the same parent. This is evidence from one renderer function. The Rust regression checks the exact rewrite and rejects volatile pointers, escaped depth locals, and depth-dependent colors.
