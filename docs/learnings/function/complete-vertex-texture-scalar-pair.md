---
title: Completing a scalar texture-coordinate store pair
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

A projected quad in an N64 renderer wrote its third vertex's S coordinate
through a signed halfword at byte offset 8 and used the T member for the
next store. Writing T through a signed halfword at offset 10 reduced the
live byte score from 60,314 to 60,119 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.
Both writes use the same vertex record, and their order and stored
values are identical in the two C forms.

The same T rewrite in a different projected quad case scored 60,554 in
the scratch judge. The two cases need separate proposals.
