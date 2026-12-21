---
title: a dead load beside a stepped field is a step by zero
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 24-instruction N64 object update, SN GCC 2.7.2 (0006). The target loads a halfword into a register that the next
instruction overwrites, with no store to that halfword (`lhu $v0, 0x28($s0); lhu $v0, 0x2A($s0); ...; addiu $v0, $v0,
-1; sh $v0, 0x2A($s0)`). m2c drops the dead load.

The source change, and the measured result before and after (scores, the judge used):

The pair was moved by (0, -1): `p->x += 0; p->y += -1;` on `s16` fields. `fast_judge.py` with `--toolchain` and
`--replace-flags`: 140 for the draft; 100 with the statements in the target's order but no zero step; 0 with it. An
exact `compiler_experiments` trial applied with `suggest` recorded the match.

Why it works, or the idea behind it:

The dumps (`passes.py --save`) show the store to `p->x` still there in `.lreg` and gone in `.greg`, so the store is
removed during or after register allocation, too late for the load to be found dead. (That reload recognises storing back a
value just loaded is a hypothesis: this compiler's source isn't public.)

It also separates the builds, for the same C and flags: 0006 and 0004 drop the store (0 and 60), 0001 and KMC GCC 2.7.2
keep `sh $v0, 0x28($s0)` (160 and 320). A dead halfword load with no store is evidence for the later SN builds.

What did not work:

- An inline helper `move(Pair *p, s16 x, s16 y)` called with `(0, -1)`: 920, the address of the pair is materialised.

Repair: decomp-repair's rule `halfword_pair_zero_step` (RetroReversing/decomp-repair#3852) adds the zero step where the
target has two such loads into one register off one base.
