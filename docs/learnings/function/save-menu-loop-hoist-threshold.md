---
title: Save-file menu loop: call copies per arm and preheader locals written inline
kind: function
compiler: SN64 GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2
evidence: verified
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 683-instruction save-file menu of an N64 game (SN64 GCC 2.8.1, `-G0 -mips3 -O2`): a 16-entry loop that decodes each
entry's name and company into stack buffers and draws them, highlighted (flag 1) or not (flag 0), then formats and draws
its size with `sprintf(buf, "%d", ...)`.

The source change, and the measured result before and after (scores, the judge used):

Saved best 345 (saved-register rotation only) -> 0:
- The non-highlighted arm's `draw(buf, ...)` after its `if (state) { ... } else { ... }` written at the end of both
  arms (jump2 merges them back): 345 -> 80. The copies are refs in global.c's priority (floor_log2(refs)*refs/live):
  the buffer pointer then outranks the loop counter. Family `join_call_into_arms`.
- The loop's `scale` (1.0f), `pBuf = buf` and `pColor = &color` preheader locals written inline at every use in the
  loop: 80 -> 0 together (float alone 120, pointers alone 60/210). loop.c (move_movables) hoists invariants when
  `threshold * savings * lifetime >= insn_count`; the inline uses make the loop longer at loop time, so the two-use
  `EMPTY` string high part stays in the loop (`lui $a0` directly, as in the target), and loop.c's own hoists of `&color`
  and `buf` land after the float constant in the preheader, the target's order. Family `preheader_local_inline`.

Failed experiments that would otherwise be repeated:

All 240 preheader orders, a separate first-loop counter, dropping pointer locals one at a time, string literals in place
of the `D_` symbols, literal `0x19` for `x` (identical code).

What is controlled evidence and what is one function:

One function; the chain saved best -> join_call_into_arms -> preheader_local_inline -> 0 is reproduced from the library
(decomp-repair #2471). The loop.c threshold reading is from gcc-2.8.1's loop.c and the loop dump, a hypothesis for SN's
build.
