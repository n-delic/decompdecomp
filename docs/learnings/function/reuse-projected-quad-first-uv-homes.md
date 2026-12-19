---
title: reuse projected quad first uv homes
kind: function
compiler: SN N64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-19
---

Three projected quad arms in an N64 renderer decoded the first T coordinate into the
same signed halfword local. Two projected triangle arms decoded the same byte into
a different signed halfword local. Each arm initialized its coordinate before use.
One quad also carried the first S coordinate in an unsigned word even though an
unsigned halfword from an earlier calculation was available for reuse.

The linked ROM judge improved from 22,297 to 22,287 across 11,875 target instructions
when all three quads used the triangle T local and one quad put the first S
coordinate into the available halfword. Byte scaling gives a maximum of 4,080,
which fits that halfword. Casting back to the original unsigned word type at the
S output preserves the type at the call site.

Moving S alone recovered its expected register but raised the score to 22,317
because it displaced the T register in three quad arms. Moving the three T
lifetimes together recovered those instructions. Check all arms that share a local
before discarding a candidate whose changed arm looks closer in isolation.

This is one measured improvement in a partial function match.
