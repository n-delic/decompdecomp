---
title: Scheduling a single projected base UV read group
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected draw captured eight texture bytes from one scratch record into
eight separate local coordinates. Moving the byte 2 assignment ahead of
byte 4 changed the scheduler's load placement. The byte-to-coordinate
mapping, scratch writes, and output stores retained their source order
apart from the two adjacent reads.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked and
recorded score improved from 25,946 to 25,936. Both candidates used the
0x198 frame. The byte 2 load became exact. The neighboring byte 3 load
still differed. Reading the middle bytes in numeric order scored 26,446
under the same profile.

The schedule_single_base_uv_reads family reuses the checks for a group
of eight ordinary scalar destinations, an ordinary global scratch
pointer, and consecutive byte reads. It emits the exchange for one
eligible group alongside the existing two-group rewrite.
