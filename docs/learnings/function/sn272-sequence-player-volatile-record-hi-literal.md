---
title: An SN GCC 2.7.2 sequence-player state machine needs its whole request record volatile, and m2c's hi-literal pointer is the plain global
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 173-instruction N64 audio function from an SDK-sample-style sequence player: a jump-table `switch` on a request
record's state (idle: take the requested song, bounds-check it, start its DMA with `upkReadEntry`; loading: wait on
the DMA message queue, `alCSeqNew`, `alSeqpSetSeq`, `alSeqpPlay`; fade in / fade out by a halfword step with
`alSeqpSetVol(seqp, (s32)(vol * masterLevel))`; stopping: wait for the player), then a master-level update.
Saved under `sn-n64-272-0004 -O2` at 4740; exact under `sn-n64-272-0006` with the same flags.

The source change, and the measured result before and after (scores, the judge used):

A plain rewrite from the target, not the saved best, was exact at the first compile (app judge, `fast_judge.py`).
One edit reverted at a time from the match (0006): the record not `volatile` (only `state` volatile, as the saved
best had) 4305; m2c's `p = (f32 *)0x80020000;` in one arm and `p = &masterLevel;` in the other, read as `*p` (GCC
hoisted `lui %hi(masterLevel)` into the arm) 1115; `upkReadEntry` with two arguments instead of its matched four
(the target sets `$a2`/`$a3` to two tables before the call) 860; the halfword step read without its `(s16)` cast on
a `u16` member 560 (a `volatile s16` member is exact too); `state = 2` before `alSeqpPlay` instead of after 390.
The same C under `-0004` scores 2105.

Failed experiments that would otherwise be repeated:

Tuning the saved best (its `do { } while (0)` fences, the `once_0` goto, `func_8000DAB0(-1, &state)` leftovers) under
either build: the record's missing `volatile` alone kept it above 4000.

What is controlled evidence and what is one function:

One function. The signs that the whole record is volatile: a word member stored and reloaded at once
(`sw v1,4(a0); lw v0,4(a0)`), the switch value loaded twice, and `lhu; sll 16; sra 16` for a halfword member.
