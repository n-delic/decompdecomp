---
title: SN GCC 2.7.2 changes the comparison sequence when integer bounds start in the opposite order
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

One projected triangle path loads two signed halfword depths into locals and uses them to initialize signed 32-bit lower and upper bounds. Starting with the second depth as the lower bound and the first as the upper bound lets the guard compare the two loaded values and exchange the destinations when the first is smaller. Both forms yield the same ordered pair before incorporating the third depth.

The private linked score moved from 66,875 to 66,830. The app judge saved the symbolic candidate at 67,010, down from 67,055. The original compiler emitted one fewer instruction and retained the 0x190-byte stack frame.
