---
title: An IDO -O1 video-mode switch stuck at a frame 0x10 too large, the record passed by value
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 183-instruction N64 function of a puzzle game (`ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`) that
hands one of three 0x50-byte video modes to a setter by the console's TV type, then patches two entries of the mode
table. Its saved best stayed at 2280 through 66 attempts: `sp = MODE; f(sp.f0, sp.f4, sp.f8, sp.fC);` with a record local.

What told it apart: the frame was 0x70 for the target's 0x60, with the copy at `$sp + 0x20` where the target copies to
`$sp` itself (`or $t1, $sp, $zero`) and loads `$a3`..`$a0` from 0xC..0x0($sp) before the `jal`. No local can live at offset
0 of a frame that makes calls: that is the outgoing argument area, so the copy is an argument. `$ra` at 0x54 agrees (0x50
bytes of arguments below it). Earlier notes had seen both facts and tried other shapes for the local.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, the 0 confirmed by `setup.py try`:
- from the saved best, the three calls as `f(MODE);` with the prototype to match, and the local dropped: 2280 -> 0. One edit;
  its `M2C_FIELD` stores and `&TABLE + 0x28` spellings were already exact and stayed exact;
- the submitted source has typed records instead (`f(MODE)`, `TABLE[2].comRegs.width = ..`): also 0, at the first compile;
- from the untouched m2c draft (`M2C_MEMCPY_ALIGNED(sp, &MODE, 0x50)` and four unset `subroutine_argN` locals): 6436 -> 300
  with decomp-repair rule `record_argument_by_value`, then 0 with `unknown_symbol_offsets`.

Library: the rule already turned the saved best into the exact source, but the app's pinned library predates it. The m2c
draft's form was missing and is now two more sites of the same rule.

Failed experiments that would otherwise be repeated (earlier agents' notes):

- the record local declared before or after the saved call result (2280 each), the block as `s32 v[20]` (2661), the call
  result set to 0 first (2480): no declaration order moves a local into the argument area.

What is controlled evidence and what is one function:

One function. The same shape was measured on another one (ido-o1-record-argument-by-value-and-epilogue-start.md).
