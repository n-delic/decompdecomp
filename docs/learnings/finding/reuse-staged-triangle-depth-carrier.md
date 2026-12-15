---
title: Reuse a halfword depth carrier in a staged triangle
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A large N64 renderer negates three screen depths into a block-local signed word
and narrows each result at its vertex store. Other output paths already stage
their depth writes with a function-local signed halfword.

Reuse the existing halfword for the first two capture/store pairs. Each capture
still negates the zero-extended depth as a signed word. The signed-halfword
conversion now happens at assignment, and the value has no intervening reads.
The third vertex retains the word temporary. The write order stays the same.

The linked judge improved from 57,367 to 57,222. Both candidates emitted 11,805
instructions, with a stack frame of 0x1c8. The rewritten candidate gained one
exact aligned instruction. The existing direct-store staging repair produced
no candidate from this input because the triangle already had staged stores.
These scores come from one function and one compiler configuration.
