---
title: Grouped RGB565 blue extraction improves a projected overlay decode
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-16
---

A projected overlay decoder captured a packed halfword, extracted red and green, and delayed the blue calculation until the output vertex store. Moving the existing masked blue shift next to the red and green assignments kept the resulting halfword and output store the same.

The linked score improved from 50,807 to 50,692. Both candidates emitted 11,814 instructions and used a 0x1c8-byte frame.

The Rust `gather_packed_overlay_rgb565_blue` family checks that the packed input and the result are ordinary locals with only the recognized uses. It rejects incoming jumps that could bypass the earlier capture.
