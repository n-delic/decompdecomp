---
title: Expose two byte-store constants on the leaves of a short-circuit case
kind: function
compiler: SN GCC 2.7.2
evidence: verified
date: 2026-12-05
---

A switch case in an N64 function tested a byte beside the switch selector, then tested a byte table only when needed. A second byte table resolved the fallback. Both results stored one constant through the selector's address. The target rematerialized the selector address on entry to the case, and the two branch paths used one byte store in a jump's delay slot.

The exact compiler profile was `sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`. The saved source used an uninitialized case base and selected a temporary byte before storing. Assigning the base from the selector array in a `do { } while (0)` reduced the linked score from 430 to 240. Spelling the fallback with labels and still carrying the temporary reduced it to 40. Expressing each constant as a direct store on its own leaf, with the same tests and short-circuit order, gave score 0. The compiler shared the store and placed the constants in the branch paths.

The Rust-only `guarded_byte_constant_store` family reproduces the combined edit when the target shows the matching symbol, branch constants, join and delay-slot store. This is one verified match. The source fence's effect on scheduling remains a hypothesis.
