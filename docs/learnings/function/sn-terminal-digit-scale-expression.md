---
title: SN GCC schedules a terminal digit conversion with staged scaling
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 routine packages its final pair of byte fields as a decimal
value. The baseline scored 30. It loaded the tens byte, formed five
times that value, doubled it and added the ones byte before passing
the sum to a helper.

The exact source captures the tens byte before the call and places
the remaining calculation in a GNU statement expression used as the
argument. It computes `(tens << 2) + tens`, then shifts the result
left by one, reads the ones byte once, and yields the sum. The
largest intermediate before adding the ones byte is 2550, so the
signed 32-bit shifts are defined for the full unsigned-byte range.
The app verified score 0 without a profile change. The staged
expression and its placement are observed together in this case.
