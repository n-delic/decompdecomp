---
title: A bounded halfword loop index keeps the signed extension around a call
kind: finding
compiler: SN64 GCC 2.8.1 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-13
---

A 34-instruction routine called a helper 34 times, using the loop index
in a scaled argument. In the faithful word-counter source the index
was explicitly cast to signed halfword at the arithmetic argument and
loop bound. That source scored 1090 on SN64 GCC 2.8.1 with the flags above.

Declaring the index as a signed halfword and removing the two casts
produced an exact app match, score zero. The call sees index values
from 0 through 33, and the tail test sees values from 1 through 34.
All values fit the new type, and arithmetic in the call argument still
promotes the signed halfword to int. The target includes a signed
halfword extension at the tail bound and at the next argument setup.

The earlier source fed the shifted value back into the persistent
counter. Its KMC score of 425 measured that different recurrence.
The controlled comparison uses the faithful word-counter source. The Rust
`bounded_halfword_call_counter` repair starts from the faithful
loop and requires the literal bound and every index use to be proven.
