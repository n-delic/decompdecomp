---
title: Capturing the next screen pointer during the current vertex payload
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

The target loads the third screen pointer while it is finishing the second
vertex's color and depth writes. The next vertex reads x, y and z through
that pointer. Capturing it after the second vertex's texture-coordinate
writes and using it for those three reads preserved both cursor
publications and lowered the live byte-judge score from 61,555 to 61,360.

The compiler profile was
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. The scratch
candidate kept frame size `0x1a8`. Capturing the first projected triangle's
next pointer at the same relative position scored 61,595, while taking
that snapshot at the start of the next vertex tied at 61,555.
