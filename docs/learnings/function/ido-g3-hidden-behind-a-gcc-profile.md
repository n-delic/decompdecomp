---
title: IDO -g3 hidden behind a GCC profile that scored 10 (a constant in $t6, an unfilled jr slot)
kind: function
compiler: ido-7.1 -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

What the function looked like and the exact compiler and flags:

- A 7-instruction setter in an N64 game whose default is `ido-7.1 -O2 -mips2`: `A = 0x3E8; B = 0;` on two `s16` globals.
  The target is `addiu $t6; lui $at; sh $t6; lui $at; sh $zero; jr $ra; nop`.
- The plain C scored 160 at the project's flags: IDO moved the last store into the `jr` slot. It scored 10 under
  `gcc-2.7.2-kmc -G0 -mips1 -mgp32 -mfp32 -O2 -g` and under `sn-n64-272-0001`, whose only difference is the constant in `$v0`.
  The function was left on the KMC profile.

The change and the measured result:

- No C edit. `ido-7.1 -g3` is exact with the saved C at `-O1` and at `-O2` (isolated judge), and the
  `-g3 -O1 -mips1` trial is recorded at 0 in the app. The code does not tell the two levels apart; `-O1 -mips1` is what the
  matched IDO functions around it use.
- The tell is both halves at once: a first temporary in `$t6` is IDO's, and `jr $ra; nop` after a store that could have filled the slot
  is `-g3`. One low score under a GCC is no evidence of a GCC in a function this small.

Failed experiments that would otherwise be repeated:

- Under the GCC profiles: the stores swapped (45), a local or `register` temporary for the constant (10, still `$v0`),
  the globals as an array or a struct (1000).
- `ido-7.1 -O1` without `-g3`: 160, the same as `-O2`.

What is controlled evidence and what is one function:

- One function. The rule is docs/learnings/finding/ido-g3-keeps-codegen-order.md.
- The app: the profile probe tried `-g3` only among the levels of the function's own compiler, so a function that had left IDO
  never got it. `profile_probe.project_default_twins` now plans the project's flags with `-g3` for those. No repair
  family: there is no C edit to propose.
