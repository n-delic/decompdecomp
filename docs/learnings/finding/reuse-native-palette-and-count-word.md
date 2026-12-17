---
title: Sharing a word palette offset and reading the signed loop count directly
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native draw kept the scaled byte offset into a palette table
across its loop. Reading the signed header count directly into
its countdown, and holding the offset in a word used for a mode
flag only in other switch arms, made the signed load, guard,
countdown store and palette shift agree with the target. The
palette spill and reload used the target registers at a different
stack address.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
full linked comparison measured 29,434 before and 29,146 after.
Changing the count alone measured 29,579. Sharing the word for the
palette offset alone measured 29,464. A separate layout put the
offset at the exact stack address but measured 33,177 overall.
