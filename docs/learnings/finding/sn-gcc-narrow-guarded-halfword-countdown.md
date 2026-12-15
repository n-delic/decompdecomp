---
title: Compare the guarded halfword countdown at its input width
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A face loop loads a signed halfword into a word counter, enters only
when the count is positive and subtracts one on each back edge. Casting
the decrement result to a signed halfword in the loop comparison reduced
the isolated linked score from 58619 to 58579. The assignments and the
word storage remain the same.

Writing the decrement directly, predecrementing in the condition, moving it
before the pointer step, and using a scoped word temporary all tied the
original score. The comparison cast relies on the positive halfword entry
range and on every path to the test passing through the decrement.
