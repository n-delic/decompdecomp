---
title: IDO -mips1 puts a nop after a load nothing else can follow; -mips2 never does
kind: finding
compiler: ido-7.1, ido-5.3, -mips1 / -mips2
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- An N64 game whose default is `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. Near-misses of 160 and 200
  that `-g3` brought to 100 and no further. The row left was one missing `nop`: the target ends
  `lhu $v0, 0x1e($sp); nop; lw $ra` or `lw $v0, 4($sp); nop; jr $ra`, ours has no `nop`.

The rule:

- A MIPS I processor doesn't wait for a load, so under `-mips1` IDO's assembler writes a `nop` after a load when it finds nothing
  else to put before the next use, the epilogue included. Under `-mips2` it writes no such `nop`: the use can come next.
- `-mips2` also shows by `beql`/`bnel`, `ldc1`/`sdc1` and `trunc.w`.
- Measured on the 17,148 matched IDO functions of 19 N64 projects: all 682 with a `nop` right after a load (one that is not in
  a branch's slot) are `-mips1`, all 6,300 with the second kind are `-mips2`. No exceptions; the others show neither.
- No tell: a `nop` after `mtc1` or `mfc1` (about 1,000 `-mips2` functions have one).

Measured result (score before -> after, and which judge):

- Saved C unchanged, own flags -> exact in the app. With the tell: 160, 200, 200, 200 with `-g3 -O1 -mips1`, 160 with
  `-g3 -O2 -mips1`, and 100 on a GCC profile with `-g3 -O1 -mips1`. With `-g3` and `-mips2` they stay at 100.
- Without it (the difference is only order, or an `mtc1`'s `nop`): 60, 120 and four at 320 with `-g3 -O1 -mips1`; with
  `-mips2` they stay at 60 to 160. So `-mips1` is worth a trial where the code says nothing too.
- 565 of the game's 852 open IDO functions show `-mips1` and were on a `-mips2` profile.

What did not work, so nobody repeats it:

- `-g3` or another `-O` level with the wrong instruction set: the `nop` is still missing (100), whatever the C.

The app: `arch/mips_profile_evidence.mips_isa` reads the tell. `profile_probe.level_probes` judges an IDO function's levels (and `-g3`)
under the instruction set it shows, and the brief says so (`ido_isa_hint`). Code that says nothing gets the project's most used
per-function profiles as before (`project_common`). No repair family: there is no C edit.
