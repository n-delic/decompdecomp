---
title: SN64 snapshots a nonvolatile loop bound before a read-only walk
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 record scan wraps its counter when it reaches a signed global
limit. The target loads the limit once before the loop and compares
against that register on each iteration. The source contains no calls
or writes to memory, and the bound has an ordinary signed word type.

Introducing a pre-loop signed word local for the bound and using it in
the wrap test took the linked score from 120 to 0 under SN64 GCC 2.8.1
with `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.
The snapshot leaves the table access and local counter updates intact.
The measured result establishes one target's compiler behavior. Calls,
indirect writes, and volatile bounds require separate proof before
changing when the bound is read.
