---
title: SN64 shares a signed halfword conversion across a store and call
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 function stores a word parameter into two signed halfword
destinations. The target then passes the sign-extended low halfword as
the second argument of a helper call. The target extends that argument
in place and stores its low halfword to the global in the call delay slot.

The inherited source scored 70 but passed a full-width value and an extra
argument. The target prepares the signed low halfword, and the callee
overwrites the third argument register before using it. The following
controlled comparisons start with the source corrected using that evidence.

All four variants were linked against the same target with SN64 GCC 2.8.1 and
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

| Faithful source change | Score |
| --- | ---: |
| Cast the second argument to signed halfword at the call | 180 |
| Overwrite the word parameter with its sign-extended low halfword | 400 |
| Put that conversion in a fresh word local used only by the call | 180 |
| Use the fresh converted word for the halfword store and the call | 0 |

Sharing the result preserves the call argument and the stored low bits.
The byte comparison establishes the result on one target. The repair
requires a source that already shows the two-argument call and its
explicit signed narrowing.
