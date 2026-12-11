---
title: SN GCC 2.7.2 can need explicit sign paths before a shared quotient shift
kind: finding
compiler: SN GCC 2.7.2
evidence: observation
date: 2026-12-11
---

A text display-list routine implements signed division by four through a
sign correction followed by an arithmetic right shift. The target tests
the sign with a branch, copies the original input into the result
carrier in the delay slot, and applies the bias on the negative path.
Both paths then share one shift.

A ternary expression for the bias caused the compiler to fill the delay
slot with the shift and generate a separate shift on the negative path.
Giving the result carrier an explicit assignment on each sign path and
joining before the shift reproduced the target branch geometry.

```c
if (width < 0) goto negative;
result = width;
goto bias_done;
negative:
result = width + 3;
bias_done:
result = (result >> 2) + offset;
```

The exact local ROM judge went from 555 to 355 under
`sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float`. The replay
also reduced the saved score from 2665 to 2465 with the project's 0001
assembler. The compare and result registers still differed from the
target. Straight `width / 4` and in-place bias updates triggered a
branch-likely form or kept the wrong delay slot in this function.
