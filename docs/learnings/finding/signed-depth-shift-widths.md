---
title: Signed depth shifts from halfword reads
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: widen_signed_shift_locals
date: 2026-12-11
---

An N64 display-list builder reads signed halfword depths, keeps minimum and
maximum values for clipping, and right shifts those bounds by two. The target
uses a 32-bit arithmetic shift on each bound. The narrow draft locals gave SN
GCC extra extension and truncation work after copies and conditional
assignments. Some shade-table indexes apply a bias of three to a negative
halfword before the shift, which stays within the signed halfword range.

The exact judge scored a candidate at 589,533 before the change and 527,898
after the registry emitted a combined promotion of 56 bounded shift locals.
A narrower hand edit on the same seed scored 547,753 and shrank the frame
from 0x3F0 to 0x2A0. The target frame was 0x190, so the shrink was partial.
The Rust tests exercise paired promotion and refusal when a local has a write
that can overflow its old width. The judge scores are measurements on one
routine.

Replacing the explicit negative bias and shift in the shade path with division
by four scored 600,923 on the earlier seed. Rewriting the fixed-point matrix
bias and shift as division by 4096 gave the same score as that seed.
