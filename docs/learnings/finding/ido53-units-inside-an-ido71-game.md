---
title: An IDO 7.1 game with ido-5.3 units: struct copies through $at say so, and the saved profile never tries it
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game whose matched functions are mostly ido-7.1 (`-g3 -O1 -mips1` and `-O1 -mips1`, `-O2 -mips1`).
Two functions in two other units (a 162-instruction attract-mode loop and a 152-instruction replay-header saver in an
overlay) were saved on `ido-7.1 -O2 -mips2` drafts at 12633 and 12695. Both copy small records: a 0x18-byte local
initialised from a static (`lw $at, 0($t7); lw $t0, 4($t7); sw $at, 0($t6); lw $at, 8($t7); sw $t0, 4($t6); ...`,
one load ahead of each store) and unaligned 4-byte and 2-byte records (`lwl/lwr $at`, `lbu $at`). ido-7.1 copies
the same C in pairs through `$t9/$t8` (`lw $t9; lw $t8; sw; sw`) and never uses `$at` for a record copy.
This is the tell `ido-g3-o1-gbi-macro-block-temps-and-member-relocations.md` records ("ido-5.3 copies records
through $at"); here it is what decides the compiler of a whole unit inside a 7.1 game.

The source change, and the measured result before and after (scores, the judge used):

- Attract loop: the unit's matched twin's C adapted (one sprite layer fewer): ido-7.1 -g3 -O1 -mips1 1545 (the record
  copy and every register after it), ido-5.3 -g3 -O1 -mips1 215, then two adjacent initialisations swapped
  (`result = 1;` before `flag = 1;`, the library's `allocation_lever` finds it) -> 0. Applied per function with an
  exact `compiler_experiments` trial.
- Replay saver: typed externs for the overlay-collision addresses (a record at the colliding function's address,
  so `%hi(sym+0x48)` relocations stay) -> 798 on 7.1, 616 on 5.3, then a 4-byte frame gap (`ido_sp_frame_gaps`)
  -> 0 on ido-5.3 -g3 -O1 -mips1.
- In the same session, three other functions of the game matched on ido-7.1 (`-g3 -O1 -mips1`, `-O1 -mips1`): the
  record-copy shape is per unit, not per game.

Failed experiments that would otherwise be repeated:

- Respelling the record copy on 7.1 (assignment, initialiser from the static, `memcpy`-free member copies) changes
  nothing: 7.1 always pairs the loads.
- The app's profile probes for these functions tried other 7.1 levels and `-mips2` only; none tried ido-5.3. Check the record copies before settling a unit on 7.1.

What is controlled evidence and what is one function:

Verified on two functions in two units, each exact under the judge after the per-function trial; the $at copy as
the 5.3 tell is controlled in the entry cited above.
