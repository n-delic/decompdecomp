---
title: Deferring an RGB565 green copy to its scaling guard
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected triangle renderer extracted green into a word, then copied it
to a private unsigned halfword before decoding the remaining channels.
The following RGB565 decodes used distinct local destinations. Moving the
halfword copy past those decodes shortened the span between its write and
the optional scaling block.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score improved
from 39,541 to 39,521. The frame stayed at 0x1d8 and the candidate emitted
11,829 instructions both times. The compiler moved a blue shift and
used a different register for the second green channel. The corresponding
target stack store remains unresolved.

Scaling the staged word directly and copying it in the unscaled branch
worsened the same candidate to 40,806. The measured improvement moved
only the copy, keeping the extraction and the scaling control flow.
