---
title: Ordering the two byte reads of an updated texture halfword
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected overlay updated an eight-byte texture record with halfword
writes before reading the individual bytes into coordinate locals. Moving
the read at offset 4 before the read at offset 5 in C put the compiled
byte loads in target order, offset 5 followed by offset 4. Both reads
still followed the write to their halfword.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, both instructions matched
exactly, and the independently linked score improved from 35,485 to
35,460 with a 0x1a8 stack frame.

The `schedule_overlay_high_texture_bytes` repair uses the same scratch
pointer, macro and local destination checks as the preceding overlay
read schedule.
