---
title: A guarded sound-command wrapper's 8 extra frame bytes come from no natural source shape; the missing argument is the real fix
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 27-instruction N64 sound wrapper in a racing game (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): `if (playerCount
!= 1) return 0;`, then `vol = arg1 * 5` as an `s16`, then `func_800561D8(0x37)` when `vol` is 0, otherwise
`func_80056004(0x37, arg0, vol)`. Its twin (the next function but one, `* 0x3B`, command 0x38, no `return 0`) has the same
shape. Two matched neighbours without the `playerCount` guard (`sendSoundCmdA/B`) have the same body and a 0x18 frame.
The guarded pair has 0x20 (`$ra` at 0x18), with no load or store in the 8 bytes at 0x10.

The source change, and the measured result before and after (scores, the judge used):

The saved best (115, after a Haiku run) had two faults that hid each other: `func_80056004` was declared and called
with two arguments, and a `volatile u64 scratch;` local made up the frame. The target sets `$a2` (`sra $a2, $v0, 16`,
the sign-extended product) just before the `bnez` that leads to the call: the callee takes `(s32, s16, s16)`, as the
neighbours' matched C says. Passing `temp` as the third argument, with nothing else changed, scored **115 -> 0**
(`fast_judge`). Written cleanly as the neighbours' shape (`void` callees, `if (vol == 0) { func_800561D8(0x37);
return; } func_80056004(0x37, arg0, vol);`) it scores 4: only the four frame rows are left. The app's
automatic local pass (`inferred_frame_reservation`) then added `char __repair_stack_padding[8];` and recorded the match.

The frame is still unexplained. combine.c (line 10839 in 2.7.2) inserts `(use (reg N))` at a label when a dead
register's death note has no insn left to sit on, and such a pseudo gets a spill slot nobody touches
(docs/learnings/finding/unused-spill-slot-from-folded-loop-entry-compare.md). That would fit the guard's label, but no
variant below leaves a `(use (reg ...))` in the `.combine` dump.

Failed experiments that would otherwise be repeated:

All of these give the 0x18 frame (cc1 `-dc` run directly on the app's preprocessed prelude: `.frame` size and any
`(use (reg` in `.combine`), and the judged ones score 4 or worse:
- every width of `arg0` (`s16`, `s32`, `u16`, `s8`), `arg1` (`s16`, `s32`, `u16`, `u8`, `s8`), `vol` (`s16`, `s32`,
  `u16`), the product written `arg1 * 5`, `(s16)arg1 * 5`, `(s16)(arg1 * 5)` and `arg1 * 5 & 0xFFFF`, with `s32` and
  `void` return types (480 combinations, all 0x18);
- K&R definitions (`short` parameters promoted, then converted);
- the body as a `static inline` helper, with the command, the volume, a multiplier or the siblings' `flag` as its
  parameters (`snd(0x37, arg0, arg1 * 5)`, `sendSoundCmd37(arg0, arg1, 0)`) or returning a value;
- the guard as an inlined predicate (`isSingle()`, `getCount() != 1`), a `switch (playerCount)`, `playerCount` or the
  comparison held in a local, a constant local `one = 1`;
- the siblings' `cmd = (-((flag << 16) != 0) & 0x237) | 0x37;` with `flag = 0` (cse folds it whole);
- `vol` computed before the guard, `arg1 *= 5` in place, a `goto end`, an `if`/`else` pair, a result local;
- `-g` added (303: it changes the code, not just the frame).

Only an unused 8-byte local gives 0x20: an array (`s32 pad[2]`) or a `volatile u64`.

What is controlled evidence and what is one function:

The missing-argument fix (115 -> 0 alone) and the frame survey are measured on this one function; the twin and the two
neighbours share the shape. Which construct the original source had for the 8 bytes is not known: an unused local
array is the only one found. The repair library's `missing_call_argument_local` should find the argument once
requests 1797899639-05b8 and 1797900093-5c9f (the `sra` write carried across the branch to the call's label, and the
`$a3 = $a0` prologue scratch copy not counted as an argument) are built.

The twin (`* 0x3B`, command 0x38, a `void` body with no `return 0`) went the same way, measured with `fast_judge` and
then recorded by the app: the m2c draft's own nested `if (playerCount == 1) { ... }` with only the third argument
added scores 4 (the four frame rows), and `prove_chain.py --families inferred_frame_reservation` takes that to 0 in
one step; the twin's matched C with `char __repair_stack_padding[8];`, constants changed, is exact. So the frame
needs no search of its own: only the argument is the permuter's gap, and the two requests above cover it.
