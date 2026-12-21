---
title: A -mips1 double constant loses its high word in the draft when IDO schedules code between the two words
kind: finding
compiler: IDO 5.3 / 7.1 -O2 -mips1
evidence: controlled
date: 2026-12-21
---

`-mips1` code loads a double constant as two words: `lui $at, 0xC000`, `mtc1 $at, $f7` (the high word, odd register)
and `mtc1 $zero, $f6`. IDO often schedules other instructions between them. The draft then compared with `0.0`, or read
a register nobody set (`unset_f7`), where the code compares with `-2.0`. Two `lwc1` of a double in memory did the same.

The fault was in the assembly given to m2c, not in m2c. `m2c_fp64.pair_free` renames odd float registers for code built
for a 64-bit FPU, and knew the two words of a double only when they were neighbours: it took the odd one for a separate
single and renamed it. A double instruction (`c.lt.d`, `mul.d`) that reads an even register after a word was last
written to each of the pair has no meaning on a 64-bit FPU, so one of those now says the function is 32-bit code
and nothing is renamed. m2c follows words apart, in either order and across a label.

Controlled on homemade assembly in seven shapes. In thirteen N64 projects (39,727 open functions) the text for m2c
changed in 527: 437 had a double renamed (398 of their saved drafts showed a `0.0` or an unset register), and 90 named a
wrong offset of one symbol. In projects compiled with KMC GCC (64-bit FPU) nothing changed.

If a saved draft compares or multiplies by `0.0` and the target has a `lui`/`mtc1` pair, redraft before tuning.
A `-mips1` target under a saved `-mips2` profile still scores badly with the right constant: compare both.
