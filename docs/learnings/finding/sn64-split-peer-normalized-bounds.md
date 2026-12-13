---
title: SN GCC 2.7.2 changes cross-arm allocation when two paths share a separate depth bound
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

A Nintendo 64 renderer reused one signed 32-bit local for normalized face depth across its switch. Two projected triangle paths used the value only between the normalization and the visibility check. Giving those paths a shared declaration of the same type preserved all arithmetic, conditions and writes.

The private linked score fell from 67,789 to 66,875. The app judge saved the corresponding symbolic source at 67,055, down from 67,969. Both candidates emitted 11,789 instructions and had a 0x190-byte frame.

The allocation dump showed that the new triangle depth local used `$a0`. The original depth local for the remaining paths moved from `$s3` to `$s7`, and the face cursor moved from `$s4` to `$s3`. The target retained the cursor in `$s4`. The net score improved even though individual register assignments diverged.
