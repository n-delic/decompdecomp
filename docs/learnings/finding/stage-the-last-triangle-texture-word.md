---
title: Stage the last triangle texture word ahead of the preceding byte reads
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: stage_triangle_overlay_texture_word
date: 2026-12-12
---

A projected triangle first writes packed texture halfwords to a
scratch record, then reads the high and low bytes as coordinates. In
two overlay paths, the target loads the next face halfword before
reading two bytes from the preceding scratch words. Its scratch store
still follows those reads.

Capture the next halfword in a `u16` local after the preceding
halfword's store, before the two coordinate reads. Use that local at the
original scratch store. This preserves the scratch record's updates and
lets SN GCC schedule the incoming load independently of the outgoing
store.

On a private N64 renderer, applying the change to both triangle paths
reduced the linked score from 78,854 to 78,694. The compiled instruction
count stayed at 11,779 and the frame remained 0x190 bytes. The target
and candidate then agreed through the texture-word loads and adjacent
byte reads in that window. The third horizontal coordinate still used
a different register.
