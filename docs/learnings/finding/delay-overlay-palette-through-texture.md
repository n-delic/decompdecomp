---
title: Scheduling an overlay palette shift with texture byte reads
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected overlay extracted a palette nibble from an unsigned packed
index and read eight bytes from an updated texture record. Moving the
nibble shift after the read of byte 4 and exchanging the reads of bytes
2 and 3 put the shift at the target instruction. The halfword updates
kept their order, and each byte read still followed its halfword update.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
score improved from 34,684 to 34,624 in a 0x198 frame. Moving the nibble
shift alone left the score at 34,684.

The `delay_overlay_palette_through_texture` repair checks that both
palette locals are unsigned halfwords with no escaped address. It checks
the intervening straight-line assignments for changes to the packed
index or uses of the extracted nibble.
