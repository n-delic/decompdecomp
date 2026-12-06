---
title: SN GCC stages a signed halfword record offset before the base
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

In an N64 record updater, one table access uses a 20-byte stride
and a field at byte offset eight. The inherited score-155 spelling
used bitwise OR for the field offset. Since the stride can already set
that bit, this can address a different byte. The faithful baseline
used addition and scored 260.

Two equivalent arms on the index's low bit each form the same
full-stride address. The field access then adds eight. Along with an
ordinary pointer declaration, this scored 40. Giving the later record
test a separate pointer and reusing the existing signed halfword carrier
for the alternate source index gave 10. Explicit integer address
addition on that alternate arm gave 5. These are linked results under
the same profile.

The final change staged one signed halfword read, computed its 1296-byte
stride and bias inside a GNU statement expression, then added the
existing base. The stride chain computes 81 times the index and shifts
left by four. The unsigned operations produce the same word bits
as the original signed product, which fits in a signed word for the
entire halfword domain. The app verified the combined source at 0.

In the isolated replay, plain local declarations for the index and
offset also scored 0 when the final addition used the O32 integer
address. The signed pointer-addition control scored 5. The Rust
repair generates the plain staged form when the target carries the
same signed load, stride, bias and base-add sequence. Its generated
source independently linked at 0.
