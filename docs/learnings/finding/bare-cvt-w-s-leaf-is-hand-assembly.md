---
title: A leaf that is only cvt.w.s and mfc1 is hand-written assembly in an IDO game
kind: finding
compiler: ido-5.3 (-mips1, -mips2)
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

- A four-instruction leaf in an N64 game built with `ido-5.3 -O1 -mips1`: `cvt.w.s $f4, $f12; mfc1 $v0, $f4; jr $ra; nop`, called as a
  float to int conversion. Agents had come back to it eight times (700 for `return (s32) arg0;`, 200 under `-O2 -mips2`).

The rule:

- C's float to int conversion truncates, so IDO 5.3 at `-mips1` puts `cfc1`, `ori`, `xori`, `ctc1` around the `cvt.w.s`
  (checked for `int`, `unsigned`, `short` and `long long` results) and at `-mips2` writes `trunc.w.s`. A `cvt.w.s` with no
  `ctc1` rounds in the current mode, which no C conversion asks for, and IDO has no inline assembly.
- The test: three lines in a `.s` file (`cvt.w.s $f4,$f12`, `mfc1 $2,$f4`, `j $31`) through IDO's own `cc -c` give the 16
  bytes exactly, the delay slot's `nop` included, at `-O1 -mips1` and `-O2 -mips2`.
- Supporting evidence: it starts on a 16-byte boundary and the function right after it was already set aside as assembly
  (`add $v0, $zero, $a1`, which IDO never writes for a move).

Measured result (score before -> after, and which judge):

- No C match: set aside as hand-written assembly with that evidence. The test shows that assembly gives these bytes; it cannot
  exclude a compiler that is not installed.

What did not work, so nobody repeats it:

- `(s32)` and `(u32)` casts, `ido-7.1`, `gcc-2.7.2-kmc` (205, `trunc.w.s`) and the flag search.
