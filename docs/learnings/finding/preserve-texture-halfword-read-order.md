---
title: Preserve the order of packed texture halfword reads
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-19
---

A native triangle path read two packed texture halfwords through a
`const u16 *` view at indices 1 and 0, in that source order. The compiler
emitted the two loads in the opposite order. Reading each through a
`const volatile u16 *` preserved their relative order in the compiled
function. The packed coordinate values and their uses stayed the same.

The linked score fell from 23,913 to 23,903. The two loads became
register-only mismatches with the desired halfword offsets. Every
other comparison row was identical. The frame remained 0x190 bytes and
the compiler emitted 11,854 instructions in both cases. A fresh link
reproduced the complete comparison.

The repair requires a packed-coordinate source pattern and consecutive
target halfword loads at byte offsets 4, 2 and 0 through one register.
It offers each matching source block separately. The experiment
measured the pair of qualifiers together.
