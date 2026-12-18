---
title: Consecutive overlay S texture carriers
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

An N64 renderer decodes the second and third overlay vertices’ S coordinates
from bytes 2 and 4 of a staging buffer. Both byte values are multiplied by
16. The second vertex stores its coordinate with a signed halfword cast, and
the third uses an inline halfword normalizer. One carrier is shared with
other switch arms, while the other belongs to the current arm.

Exchanging the complete assignments and reads within the overlay lowered the
linked score from 28,145 to 28,125. The two byte-scaling instructions and the
two corresponding S stores now use the target registers. These were the only
four linked rows changed. The candidate still emits 11,843 instructions and
has a 0x198-byte stack frame. The measured profile was
`-G0 -mips3 -O2 -mgas -meb -mhard-float`.

Widening the third S carrier or deferring its byte scaling increased the
score. Changing the halfword cast and moving either coordinate into an idle
halfword elsewhere in the function left the score unchanged. The
`exchange_overlay_later_s_carriers` repair requires the two initialized,
non-escaping captures and their consecutive stores, plus the known
normalizer. This is a linked observation on one function.
