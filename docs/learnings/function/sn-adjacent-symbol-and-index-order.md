---
title: SN GCC distinguishes adjacent-symbol stores and scaled base operands
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

Two switch arms in a large N64 routine update the same byte table.
The saved score was 80. Staging the existing byte reads and signed
remainder, then spelling one store through a symbol verified to be two
bytes before the table, gave a linked score of 5. The linker symbol
values establish address equivalence for this project. The indices,
operands and signed remainder retain the original calculation.

The final difference was the operand order in a scaled address for
an existing word load. The exact source adds the scaled call result
by subtracting its unsigned negation from the O32 integer base.
Direct unsigned addition scored 5. The subtract-negate expression
reproduced 0 with either a signed or unsigned declaration of the
original index carrier in isolated trials. The app verified 0 under
the same profile.

The Rust repair detects the original typed field and the corresponding
return-value shift, base-first add and word load feeding the existing
consumer. It preserves the index declaration and reproduced the exact
linked result. The linker-symbol spelling remains project-specific
evidence.
