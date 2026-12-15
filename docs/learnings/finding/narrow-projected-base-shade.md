---
title: Narrow a projected base shade before the overlay draw
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A projected quad initialized its red channel from RGB565, optionally scaled
and clamped it, and read it when packing the first base vertex. The same
function-wide signed word also held a freshly computed red on the later
overlay path.

Give the base draw a block-local unsigned halfword. Its assignments already
produce an unsigned halfword, and its two read forms are a signed-halfword
cast for scaling and an integer shift for packing. The later overlay defines
its own value before reading it. The rewrite keeps the reads, writes, clip
tests and command publication in their original order.

The linked judge improved from 57,222 to 57,080 with the same 0x1c8 frame.
The new candidate emitted one additional instruction, from 11,805 to
11,806, and gained six exact aligned rows. Splitting the same phase into a
word-sized local tied the original score. Narrowing the corresponding
carrier in one neighboring arm regressed. These are observations on one
function with the stated compiler and profile.
