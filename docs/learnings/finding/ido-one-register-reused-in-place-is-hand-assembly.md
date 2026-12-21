---
title: IDO, a float-to-index lookup that reuses $t5/$t6/$f4 in place is hand-written assembly: prove it with IDO's own assembler
kind: finding
compiler: ido-7.1 (as1)
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- Four 20-instruction leaves of an N64 game (`return table[(s32)(arg0 * scale) & 0x7FF];`, two scales, two table halves),
  stuck at 60 on registers alone under `ido-7.1 -O2 -mips1`.
- The target loads the table's address in `$t5` before anything uses `$t6`, multiplies in place (`mul.s $f4, $f4, $f12`), and
  carries the index through one register (`mfc1 $t6; andi $t6, $t6; sll $t6, $t6; addu $t6, $t6, $t5`).

The rule:

- IDO's code generator hands out a new temporary for each step (`$t6`, `$t7`, `$t8`...). In this game no matched function has
  `mfc1` and `andi` in place on one `$tN`. The six that do are these four, their 27-instruction sibling (same tables), and a
  matrix routine in the same segment that was already set aside as assembly.
- The scheduled look (`lui; mul.s; addiu`, the split `la`, the `cfc1 .. ctc1` run of a cast) proves nothing: as1 expands and
  schedules assembly source too, so hand assembly looks like compiler output.
- The test: write the few lines (`l.s`, `la`, `mul.s`, `trunc.w.s $f10,$f4,$15`, ...) in a `.s` file and give it to the IDO
  `cc` with `-c -O2 -mips1 -G 0 -non_shared`. Eleven lines gave all 20 instructions, and with the addresses filled in
  exactly the ROM's 80 bytes, for all four.

Measured result (score before -> after, and which judge):

- No C match: the four are set aside as hand-written assembly, with that test as the evidence.

What did not work, so nobody repeats it:

- `-mips2` gives `trunc.w.s` and `-g3` made the saved C worse (60 -> 160).
- The assembler test shows that assembly source gives these bytes. It does not by itself prove that no C could; the register
  reuse is the evidence for that.
