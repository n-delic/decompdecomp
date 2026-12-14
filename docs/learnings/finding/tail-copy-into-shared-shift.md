---
title: Two exits shifting different locals want one shift after a copy
kind: finding
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 69-instruction recursive offset lookup in an N64 game, SN GCC 2.8.1 (`sn-n64-281`, `-G0 -mips3 -O2 -mgas -meb
-mcpu=VR4300 -mhard-float -mfp64`), returning `(s16)` of a value. The target's join is `move $a0, $v0; sll $v0, $a0, 16`,
and the switch's default arm jumps to just after it with `sll $v0, $a0, 16` in its delay slot: one variable is shifted on
every path, and the switch arms' result is copied into it first.

The source change, and the measured result before and after (scores, the judge used):

Before (105, only the `move` missing): `default: shifted = (u32) base << 16; goto exit; } done: shifted = (u32) result << 16;
exit: return shifted >> 16;`. After (0, the app's judge): `default: goto shift; } done: base = result; shift: shifted =
(u32) base << 16; exit: ...`. decomp-repair `tail_copy_shared_expression` (PR #3213) writes this from the saved best;
its child judges 0.

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` judged 400 of 796 children of the saved best without improving on 105.

What is controlled evidence and what is one function:

One function; the rule (a copy at the join makes both paths' values one pseudo, so the shared shift reads the copy) is
an observation, not a traced pass.
