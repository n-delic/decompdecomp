---
title: IDO -O1, a saved best near 0 with `volatile` on its parameters or its return slot: the qualifier is the search's, not the source's
kind: finding
compiler: ido-7.1 -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- Two functions of an N64 game, `ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`. Their
  saved C had been fitted to an `-mips2` profile without `-g3` (275 and 320). Under the right flags it scored 15 and 20.
- A 33-instruction float interpolation, three register rows at the end: `add.s $f8; swc1 $f8, 4($sp); mov.s $f0, $f8` in the
  target, `$f14` (the parameter `arg1`'s register) in ours. The C was
  `volatile f32 sp4; ... arg1 = E; sp4 = arg1; return arg1;`.
- A 39-instruction caller, two rows: before a five-argument call the target loads the stack argument first
  (`lw $t1, 0x34($sp); lw $a0, 0x30($sp)`), ours loads `$a0` first. The C had `f(void *volatile arg0, volatile s32 arg1)`.

The source change, and the measured result before and after (scores, the judge used):

- The return slot as a plain local, `f32 sp4; ... sp4 = E; return sp4;`: 15 -> 0. `volatile` dropped alone 15, the store
  retargeted alone 300. decomp-repair rule `volatile_return_slot_plain` makes both edits as one child.
- Plain parameters: 20 -> 0. Dropping either qualifier alone is also 0; plain scalar locals with both kept stay at 20.
  No JSON rule can do this (a site sees only the function's body), so it is on the repair list.
- Both are recorded as matched by the app's judge, each from an exact `compiler_experiments` trial.

Failed experiments that would otherwise be repeated:

- `prove_chain.py --families all` under the right profile found nothing: 138 children at 15, 80 at 20.
- The interpolation's exact C under the old profile scores 460, worse than the wrong C's 275, so a search there moves away
  from it.

What it teaches (say whether it is one function or a controlled test, and which decomp-repair family now does it):

- IDO at `-O1` already gives each parameter a home and loads it again in every block, so `volatile` is not needed for a
  `sw $a0` / `lw` pair. Settle the profile first, then take every `volatile` out before trying any other spelling.
- Hypothesis, from the one caller: a call's register argument is loaded after the stack argument when it is a plain
  parameter, and in written order when both are `volatile` accesses, which may not be exchanged.
