---
title: m2c's entry-tested goto walk with a stepped offset is a for loop holding a while (KMC GCC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 74-instruction N64 collector: a counted loop over records, and per record a chain walked while the node's type is 1.
The autopilot draft had both as `goto`s and scored 774 under `-g` (934 without).

The source change and scores (app's judge, under `-g`):

- inner `if (a && (v = x, t == 1)) { L: ..; if (c == 0) { v = n; if (t != 1) goto next; goto L; } }` written as
  `if (a) { v = x; while (t == 1) { ..; if (c != 0) return 1; v = n; } }`: 774 -> 76 (the remaining rows are the frame).
- outer `for (;;)` with `i += 1; off += 0x24; if (i >= n) { .. goto }` written as
  `for (i = 0; i < n; i++) { off = i * 0x24; .. }`: 76 -> 0.
- A plain typed version (`for` over `D[i]`, `node = D[i].node; while (node->type == 1)`) is exact at once. Without `-g`
  it scores 160.

Failed: a `for` loop keeping the hand-stepped offset (120); the first version with `if (.. && node->type == 1) do {} while`
(one saved register short, 488).

Controlled: the scores above, on one function. Rules: decomp-repair `goto_entry_tested_walk_while`,
`goto_stepped_offset_counted_for` (decomp-repair #4686).
