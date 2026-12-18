---
title: Scheduling adjacent texture bytes at the end of a projected UV capture
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected quad captured eight decoded texture bytes into independent
scalar coordinates. Exchanging the adjacent byte 5 and byte 6 reads
changed which register carried each shift and how the instruction diff
aligned the associated halfword store. Each byte kept its original
destination and scaling operation.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked and
recorded score changed from 25,936 to 25,816. Both candidates kept the
0x198 frame and emitted 11,846 instructions. The number of exact target
rows fell from 10,339 to 10,337. The measured score improvement reflects
changes to weighted differences across the linked function.

The schedule_base_uv_tail_reads family in schedule_scaled_uv_reads
recognizes a sequential run of eight scratch-byte reads. It checks the
global buffer, local destinations, and statement boundaries before
exchanging the two reads.
