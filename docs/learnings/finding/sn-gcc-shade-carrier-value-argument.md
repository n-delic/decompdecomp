---
title: exchange decoded red and green when a peer passes one by value
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

Two unsigned halfwords carried the green component of one RGB565 word
and the red component of the next word. Exchanging the two local
bindings within one draw arm preserved both decoded values and their
store order. The compiler then used the target's register for the red
extraction and its later shift. The linked score went from 55,362 to
55,352 with the same frame and instruction count.

The existing carrier exchange rejected the green local because another
arm passed it as the final value argument of a helper call. The call
starts with two addressed output members, so those arguments identify
a call expression. The repair still checks that the local's address
does not escape and that every other arm initializes its own value.

The measured improvement is an observation on one N64 function. The
synthetic fixture covers the by-value call and rejects passing the
local's address or substituting a macro for the helper.
