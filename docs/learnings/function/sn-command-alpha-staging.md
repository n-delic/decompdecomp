---
title: SN GCC register allocation in command color packing
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 command builder packs three color bytes with an alpha byte computed
from a separate flag. A different path of the same function passes two
coordinates to a call after adding a constant and converting to signed 16 bits.

The exact source widened the two coordinate copies. On the command path,
one copy is dead before it carries the next command pointer through
`unsigned long` and back to its original pointer type. The source loads the
pointer once at its original position. On the coordinate path, the final
signed 16-bit conversions still take the same low bits of each sum. The
pointer round trip relies on the observed MIPS O32 compiler and ABI.

The alpha expression was split into a byte load, a comparison with zero, a
negation and a byte mask. The result is 0 or 255. The source packs the three
color bytes separately using unsigned shifts, then ORs the alpha constant
into the flag and combines both parts for the original store. The unsigned
shifts also define the top-byte case when its high bit is set.

The combined edits took the linked score from 85 to 0 under the same profile,
and the app verified the match. The archived trials establish the combined
result. They leave the contributions of the pointer carrier and the color
expression staging unmeasured individually.
