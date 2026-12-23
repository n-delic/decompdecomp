---
title: A read at a global's offset as a record member keeps the base address in a register
kind: function
compiler: sn-n64-281
evidence: controlled
date: 2026-12-23
---

A 157-instruction N64 function, SN 2.8.1 `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. The target
tests a word at `G + 0x44` through `addiu $a0, $v0, %lo(G); lw $v1, 0x44($a0)` and then calls a function given `&G`
in that register.

Source changes and the app judge's scores, from a saved best at 105:

- `*(s32 *)((char *)G + 0x44)` (G used as a value): 105, an extra `lw` of G's first word.
- `*(s32 *)((char *)&G + 0x44)` or `(&G)[0x11]`: 650, the sum folds into `lw $v1, %lo(G + 0x44)` and the call's
  argument is rebuilt as `addiu $a0, $a0, -0x44`.
- `((struct { char pad[0x44]; s32 m; } *)&G)->m`: 0. A block-local `char *st = (char *)&G;` or `s32 *p = &G;` used
  by both the read and the call was 0 too.

Dropping a second call argument the callee never takes changed nothing here (0 with and without it).

decomp-repair rule `global_offset_read_record_member` offers the record-member spelling. One function: the other
compilers were not tried.
