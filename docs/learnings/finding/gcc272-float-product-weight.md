---
title: SN GCC 2.7.2 float multiply can need separately staged operands
kind: finding
compiler: SN GCC 2.7.2
evidence: observation
date: 2026-12-11
---

An N64 text drawing routine scaled a single-precision quotient by a signed
direction. A compound expression used the destination floating-point
register for the quotient. The target computed the quotient and converted
the direction in separate floating-point registers, then multiplied into a
third register.

```c
f32 quotient;
f32 factor;
/* ... */
quotient = (f32)((left + right) * 2) / scale;
factor = (f32)direction;
advance = quotient * factor;
```

The two independent single-precision locals removed six register
differences and improved the exact ROM judge score by 30. The measured
profile was `sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float`.
The change also reduced the score by 30 with the project's 0001 assembler.
The combined diagnostic replay went from 615 to 555 after this change
and a separate integer allocation change.

Changing the spelling of the expression while keeping a single assignment
left the allocation unchanged. Staging the numerator alone was smaller
progress (25 points). These are single-function measurements. The repair
tests exercise detection and maintain the original arithmetic grouping.
