---
title: Stage a word update around pointer publication
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281)
evidence: verified
date: 2026-12-09
---

A 22-instruction N64 initializer called an allocator, updated flag bits through
the returned word pointer, and published the pointer in a global. The compiler
profile was `sn-n64-281` with `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

The original compound assignment wrote the word before the pointer publication.
The target loaded the word, published the pointer, ORed in the mask, and stored
the result through the pointer. Splitting the compound assignment into a local
load, the existing publication, a local bitwise update, and a write-back moved
the app judge's score from 60 to 0.

Keep the pointer publication after the load. The staged form preserves the
value read by the update. Moving the write-back across the publication requires
distinct, unqualified storage. A character lvalue can access a pointer object's
representation and makes this reorder unsafe. The exact result is evidence
from one function and compiler profile.
