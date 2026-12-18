---
title: exchange native quad s carriers
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-18
---

Two vertices in a native N64 quad used the high bytes of different packed
unsigned 16-bit texture words as their S coordinates. Both scaled values
are in 0..4080. One was carried in a signed 16-bit arm local and the other
in an unsigned 16-bit function local.

Exchanging the carriers at both captures and both stores kept each
coordinate's value and use. The compiler put the first S coordinate in
`$t4`, matching its scale and store instructions. The linked judge score
fell from 24,876 to 24,866. The 0x190 frame and 11,847 emitted instructions
remained the same. An independent link reproduced every comparison row.

Redirecting the third green and fourth T into different halfword carriers
in isolation caused a large linked-score regression. These score changes
are observations from one function. The repair's fixtures cover both
carrier scopes and reject exchanges with a later read of the old value.
