---
title: Reuse a sibling overlay's first green halfword
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

An N64 renderer used different unsigned halfword locals for the first
RGB565 green component in sibling switch arms. Each overlay extracted
`(word & 0x7E0) >> 3` into its local and used it once while packing the
first vertex's red and green components. One arm could use a sibling's
halfword because that binding was idle throughout the receiving arm.

With SN GCC 2.7.2 `sn-n64-272-0001` and
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, moving the decode and pack
operands to the sibling's halfword changed the emitted stack store from
offset `0x166` to the target's `0x9e`. The linked judge score fell from
23,635 to 23,634, with 10,476 aligned target instructions equal. The
frame stayed at `0x190` and the candidate still emitted 11,854
instructions. Every other comparison row stayed the same.

Staging the next screen vertex pointer and splitting the packed
red/green expression without rebinding green reproduced the original
23,635 score. The two-operand binding change alone reproduced every
linked row of the improved candidate, including its later reload order.

The stack result comes from one function. The Rust fixture exercises
the two-operand change on independent overlay arms and checks that an
observed, shadowed, or bypassed binding is left alone.
