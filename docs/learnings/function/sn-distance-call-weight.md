---
title: SN GCC scope depth exchanges the distance and tag registers
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 loop over linked records loads two coordinate bounds before the
loop and keeps a record tag live across a call that computes distance.
The saved source scored 430 under
`gcc-2.8.1-pm-sn-as -G0 -mips3 -mgp32 -mfp32 -O1`.
The archived SN GCC baseline scored 125 with only register differences.

Declaring the two bound locals in the same order as their assignments
reduced the linked score to 95 on SN GCC. The assignments themselves
stayed in the original order. One single-iteration scope around the
distance call and assignment also scored 95. Two nested scopes around
that one statement exchanged the distance and tag register roles and
gave score 0. The call still runs once with the same arguments.

The app verified the exact source on the function's SN GCC profile.
The source comparison supports a register-allocation effect from the
call site's scope depth. The required depth remains case specific.
