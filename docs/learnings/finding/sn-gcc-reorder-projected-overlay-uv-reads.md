---
title: Reschedule independent projected overlay texture reads
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A projected overlay loaded all eight texture bytes from a scratch record
after writing its texture halfwords. Each read multiplied an unsigned byte
by 16 and assigned it to a distinct local scalar.

Moving the read of byte 0 after the reads of bytes 1, 4, and 2 reduced
the isolated linked score from 58934 to 58894. Moving it after byte 1
or after byte 4 instead scored 58954. The scratch writes and output
stores kept their positions.

The `reorder_projected_overlay_uv_reads` repair checks the complete read
run, the field macro, and the distinct scalar destinations.
