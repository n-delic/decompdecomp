---
title: Keep a narrow index alongside its expanded stride
kind: finding
compiler: SN GCC 2.7.2 sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-05
---

A 103-instruction N64 function used a signed halfword to index records. The target copied the load
to a saved register before forming the scaled byte offset with shifts, addition, and subtraction.
The saved source computed `(index * 39) << 4` directly from the narrow local and differed in six
register operands.

Keep the halfword local and its later uses. Assign it to a separate signed word local named
`wide`, then calculate `((((wide << 2) + wide) << 3) - wide) << 4` for the byte offset.
The combined edit scored 30 → 0 in the isolated linked judge. The running app accepted the match
with the same compiler profile. Replaying the Rust family's generated child from the saved source
also scored 0.

Widening the copy while retaining the multiplication scored 95. Replacing the inner shift by a
multiplication by eight scored 30. Loading into a wide local first and copying down to the narrow
local with the expanded arithmetic scored 42.

This is one controlled match of the combined form. The result does not identify which compiler
pass chose the registers.
