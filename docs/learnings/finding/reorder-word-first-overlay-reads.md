---
title: Interleaving texture byte reads with grouped halfword writes
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected overlay wrote three texture halfwords before reading
the individual bytes. Interleaving the reads and writes aligned
the loads of bytes 0, 1, and 2 with the target. The three writes
kept their relative order, and each byte read stayed after the
write covering its offset.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
score moved from 35,460 to 35,455 in the 0x1a8 frame. The byte 4 and 5
loads appeared in reverse target order after the change, offsetting
most of the gain from the three newly matched loads.

The `schedule_overlay_reads_after_word_updates` repair also accepts
this grouped-write source order using its existing pointer, macro, and
local destination checks.
