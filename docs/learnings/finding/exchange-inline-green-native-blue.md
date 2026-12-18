---
title: Exchange a native green operand with a later blue carrier
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A native quad took green from one RGB565 vertex and blue from the
following vertex. It used green in an inline packed RG expression
and blue in a later high-byte shift. Both values fit in either a
signed or an unsigned halfword.

Exchanging the two locals at their decodes and packed reads moved
the later blue extraction and shift to the target's `$fp`. The
green operand changed from `$fp` to `$t6`.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
the full linked score fell from 28,636 to 28,626 and the instruction
count stayed at 11,843. Two additional rows matched exactly. The
previous registry generated 97 proposals on the same source without
reproducing this exchange.
