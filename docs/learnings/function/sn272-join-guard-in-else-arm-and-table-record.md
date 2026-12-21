---
title: A guard drafted after an if/else belongs to the else arm, and a global table's second halfword is a record member
kind: function
compiler: SN GCC 2.7.2 build 0006 -G0 -mips3 -O2
evidence: controlled
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 94-instruction N64 frame-setup routine: a few set-up calls, a four-test condition around a step counter (`u8`) that
indexes a global table of 4-byte records, and three framebuffer clears. It was saved at 800 under
`sn-n64-272-0004 -G0 -mips3 -O2 -mgas -meb -mhard-float` and is exact under `sn-n64-272-0006` with the same flags.
The saved source scores 800 under both builds, so its score says nothing about which one is right.

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge, `sn-n64-272-0006`, each row added to the one above:

| edit | score |
| --- | --- |
| saved best | 800 |
| `reset(buffer)` written `reset()`: its matched C takes no argument (`callee_arity_trim`; the target's slot is a `nop`) | 600 |
| `{ char *p = T + i * 4; x = *(u16 *)(p + 2); }` written `((struct { u8 pad[2]; u16 v; } *) T)[i].v` | 300 |
| `} else { f(); } if (state == 0) { reset(); }` written `} else { f(); if (state == 0) { reset(); } }` | 0 |

The last two are independent (each alone 600 -> 300). The tells in the target:

- The other arms end in `j` to the label after the guarded `jal`, past the guard's `lw; bnez`. With the guard at the
  join every arm goes to the test. m2c writes it at the join because GCC cross-jumps the equal tails of two arms.
- `lui $v1; addiu $v1, %lo(T)` comes before `sll; addu; lhu $v1, 0x2($v0)`. The byte pointer scales the index first
  (and swaps the counter's `lbu`/`andi` registers).

Natural C is exact too: `if (step == 4) { ... } else { phase = table[step++].phase; }` on an `extern Rec table[]`.
Under build 0004 that source is 475: the step's store sinks below the table read.

Failed experiments that would otherwise be repeated:

- `*(u16 *)(T + i * 4 + 2)`, `((u16 *) T)[i * 2 + 1]` and `((u16 (*)[2]) T)[i][1]`: 750, the 2 folds into the symbol.
- `-O1` under either build: 2115 for the saved source.
- Locals for the counter, the step's store order, a masked copy: 800 to 1075 (earlier attempts, build 0004).

What is controlled evidence and what is one function:

Each edit was undone and measured alone, and two JSON rules (`global_table_second_member`, `join_guard_into_else_arm`,
queued for decomp-repair) recover the last two steps from the 600 source. That the record read keeps the offset
in the load was seen on this function only.
