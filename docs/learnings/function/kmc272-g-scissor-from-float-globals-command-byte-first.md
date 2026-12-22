---
title: A G_SETSCISSOR built from integer globals: command byte first, under -g (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:
a 48-instruction leaf that appends one scissor command from four integer globals to a display list. The saved m2c
draft scored 660 under the project's flags and 460 with `-g`.

The source change, and the measured result before and after (scores, the judge used):
with `-g`, moving the command constant to the front of the first word (`a | b | 0xED000000` to
`0xED000000 | a | b`, the order the gbi macro writes) alone took 460 to 0; the SDK's `gDPSetScissor` macro on a local
`Gfx *` is exact too (200 without `-g`). Judged with `fast_judge.py`, confirmed by the app's own recheck.
decomp-repair's rule `gbi_command_byte_first` (#4593) emits the first form from the saved draft in one child.

Failed experiments that would otherwise be repeated:
`prove_chain.py --families all -g` with the pinned v0.6.716 found nothing, only because that release predates the
rule.

What is controlled evidence and what is one function:
both exact sources are one function; the rule's own case is another scissor command.
