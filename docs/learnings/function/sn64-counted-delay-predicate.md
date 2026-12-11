---
title: SN64 counted delay retains an explicit predicate temporary
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 polling loop executes a fixed-count local delay before each
helper call. The machine draft tested the current counter, incremented
it, and branched backward on the saved predicate. Both locals were
private to the delay.

All scores use SN64 GCC 2.8.1 with
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

| Delay source shape | Score |
| --- | ---: |
| Counter starts at one, predicate before increment, backward goto | 105 |
| Same initial value and operation order, written as a do/while | 105 |
| Counter starts at zero, increment before predicate, direct loop condition | 800 |
| Counter starts at zero, increment before explicit predicate, do/while | 0 |

The last form tests the same counter values and executes the same
number of iterations. Its dead exit counter is one smaller. Confirm
the counter has no use outside the delay and that the old final
increment fits the signed counter type before using this rewrite.
