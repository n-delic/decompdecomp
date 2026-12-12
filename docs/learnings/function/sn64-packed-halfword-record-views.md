---
title: SN64 packed halfword record views and guarded palette indexing
kind: function
compiler: SN64 GCC 2.7.2
evidence: observation
date: 2026-12-12
---

An N64 renderer reads adjacent index and texture arrays from a stream of
halfword records. The triangle paths improved when each iteration took
one bounded word view beginning at the texture halfwords and used it for
most indexed reads. The first index stayed on the original record
cursor, and the cursor step stayed the same.

The exact linked score went from 135,089 to 134,099 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. The same change
limited to one triangle path scored 134,344. Applying it to both native
triangles and native quads scored 134,699. The bounded word view and a
typed union view tied on both native triangle paths.

In the native quad path, extracting the five-bit palette selector into
a halfword before the positive count guard and scaling it in the indexed
lookup improved the linked score from 134,099 to 133,174. Keeping the
field in a shared halfword scored 134,038. A volatile selector scored
134,334. Both Rust repairs reproduced the measured candidates through
the library's C interface. These scores come from one function.

On a later candidate, aligning the compiler's instruction sequence with
the judge's assembled rows associated 6,304 register references with
3,391 pseudos. The earlier fixed-window comparison associated 1,923
references with 1,218 pseudos. One depth temporary's target register
was visible at 39 agreeing uses after sequence alignment. Treat the
votes as evidence to check against the compiler dump and target rows.
