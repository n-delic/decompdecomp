---
title: Rebase a projected quad overlay as a group
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected quad overlay shared a texture coordinate with other paths, decoded
the second vertex's red component into a signed halfword, and saved the third
screen pointer before finishing the second vertex. The existing bounded red
carrier from the main quad was already dead on entry to this overlay.

One candidate scoped the fourth S coordinate to the overlay, reused the
bounded unsigned red carrier, wrote the second T before S, and used the
typed third screen pointer directly. The coordinate source was an unsigned
byte multiplied by 16. The masked red value fit both signed and unsigned
halfwords before its final zero-extended shift.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`, the full linked
score went from 28,611 to 28,537. The candidate instruction count stayed at
11,843, and register-difference rows fell from 1,284 to 1,247. The first
changed comparison row was at index 313, before the source edit, so check
the whole linked function when evaluating such a change.

The selected existing texture, screen-pointer, and color repairs generated
118 candidates. They did not reproduce the combined source. Replaying the
whole earlier candidate across other arms scored 29,150. This observation
comes from one quad overlay and does not isolate each change's contribution.
