---
title: Stage packed vertex color components before packet setup
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: stage_packed_color_pair, stage_packed_color_pair_direct
date: 2026-12-11
---

The target unpacked each vertex's RGB565 color before setting up the
display-list packet. The draft unpacked green there, then kept the packed
word live through packet setup to extract red and blue at the output
stores. Capturing red and blue as halfword locals beside green moved
the shifts into the target's block.

On an N64 renderer, changing the direct-emission paths moved the linked
score from 255,882 to 248,682. In a later draft with the quad colors
already staged, the same change for the native triangle paths moved
247,322 to 246,196. Staging the direct and scratch-buffer paths together
scored 671,643 and 668,897 respectively. The repair offers the
direct-emission paths as a separate child.

The opacity bytes have a different lifetime. A native no-fog branch
can emit vertices without assigning new opacity. If separate locals
are used for the projected paths, changes to those bytes must carry
forward to native emission. Both primary projected paths initialize
the bytes, and the overlay either replaces them or retains those
primary values.
