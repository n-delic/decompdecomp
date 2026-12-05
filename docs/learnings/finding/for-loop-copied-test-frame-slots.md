---
title: A for loop's hoisted invariant and copied entry test decide the spill slot and frame size
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A 223-instruction N64 function (SN GCC 2.7.2, `-G0 -mips3 -O1`) with three counted loops over a 0x270-byte record
table. The third loop's target computes `(arg2 & 0xFF) != 0` after the loop's `blez` guard, stores it to `0x14($sp)`
and reloads it into `$t4` in the body, in a 0x58 frame (vars 32). Six agents had written the loop as
`i = 0; if (N > 0) { flag = inline_fn(arg2 & 0xFF); do { ... } while (i < N); }` to get the store after the guard,
and two unused `volatile s32` pads to grow the frame; the spill then sat at 0x1C (saved best 2). Without the pads the
spill was at 0x14 but the frame 0x50 (22).

The source change, and the measured result before and after (scores, the judge used):

`for (i = 0; i < N; i++) { ... if (inline_fn(p->x9C & 0xFFFF0000) & inline_fn(arg2 & 0xFF)) ... }` with the flag
local's assignment gone (or kept as the body's first statement) and the two pads dropped: 2 -> 0 (app judge, linked
bytes identical). loop.c hoists the invariant into the preheader, which follows the entry test jump.c copies for a
`for`, so the store lands after the `blez`; reload spills that pseudo at 0x14 (the first slot after one earlier
spilled pseudo, slots go in pseudo order), and the `.greg` dump shows the copied entry tests' `lt` pseudos (dead,
`(use (reg 243))`) getting stack slots after it: a third `for` adds the 8 bytes the pads stood for (hypothesis: read
from the dumps, not from reload1.c).

Failed experiments that would otherwise be repeated:

The `for` form with the pads kept: 24. Earlier agents' notes: pad widths/alignment, `register`, an explicit slot
struct (10), a dead address-taken array (24), `-fno-defer-pop` (22). prove_chain over all families from the saved best
(400 judged children) found nothing: no family wrote the guarded `do` back as a `for`.

What is controlled evidence and what is one function:

One function. The library family `guarded_do_invariant_for` (decomp-repair) offers the `for` form with the
invariant inline or kept in the body, and with unused volatile pads dropped as one child.
