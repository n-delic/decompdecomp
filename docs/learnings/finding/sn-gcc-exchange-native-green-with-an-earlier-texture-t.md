---
title: exchange native green with an earlier texture T
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native rendering arm decoded a texture T coordinate before
decoding the green component for a later vertex. The T store also
precedes the packed color store. The texture decode masks a word
to eight bits and scales by sixteen, so its result fits in either signed or unsigned
halfword storage. RGB565 green also fits in either type.

Exchanging the halfword carriers while keeping their writes and
reads in order reduced the linked score from 52,318 to 52,254.
The stack frame remained at 0x1C8. Both vertex stores retained
their original operands.

The repair checks the early decode and direct T store, the later
packed green store, and the independent initialized carrier
lifetimes. The linked result was observed on one renderer.
