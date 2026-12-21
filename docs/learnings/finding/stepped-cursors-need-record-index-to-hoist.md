---
title: m2c's goto loop with a cursor per table is a for loop over record arrays (one missing hoisted lui)
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function looked like: a 49-instruction N64 loop over four controller ports. It reads a status byte from a
table of 4-byte records, passes the element of a table of 0x68-byte records to a call, stores a flag in a table of
2-byte records and then a state byte (`0x16` or `0x17`) picked by reading the flag back. The target steps one saved
register per table (`addiu $s0, $s0, 0x2`, `addiu $s3, $s3, 0x68`, `addiu $s2, $s2, 0x4`), which m2c copies as three
stepped pointers and a backward `goto`. The saved best kept that and scored 447 under this profile (846 under KMC). Its
only real difference was a call argument's address: the target has `lui $s4` before the loop and only
`addiu $a0, $s4, %lo(...)` inside; ours built the whole address in the loop.

The rule: a `goto` loop has no loop notes, so loop.c does not run on it and hoists nothing. A real loop hoists the
`lui`, but with m2c's cursors kept it also hoists the stored constants and adds a pointer, and the frame grows. Written as
`for (i = 0; i < 4; i++)` with every table indexed by `i`, loop.c makes the target's cursors itself and hoists only the
`lui`. The step in the target's registers is each record's size, not a sign that the source had pointers.

Measured with `fast_judge.py`, then recorded by the app from a `compiler_experiments` trial (0):

| source | score |
|---|---|
| saved best (goto, three cursors) | 447 |
| do/while, the cursors kept | 2454 |
| do/while, byte sums `(s8 *)&T + i * K` | 2394 |
| row arrays `T[i][k]`, the goto kept | 4853 |
| do/while, row arrays, the default `v = 0x16;` in a local | 210 |
| do/while or for, record or row arrays, each arm storing its literal | 0 |

From the exact source, undoing one thing:

- one table back to a stepped pointer: 680, 1103 and 2803; all three: 3359;
- the 2-byte table as a flat byte array, `T[i * 2 + 1]`: 2299. `T[i][1]` and `T[i].state` are both exact;
- `if (flag & 8) clear; else if (call() == 0) set;` for the negated test with the clear in the `else`: 747 (it adds
  a `j` round the clear; the target has `bnel` with the `sb $zero` in its slot);
- the select written `x = flag ? 0x16 : 0x17`: 225, or through a local: 15 to 225, mostly the byte in `$v1` for `$v0`.

Failed experiments that would otherwise be repeated: earlier notes tried each half alone (a clean loop with pointers, or
the goto with other spellings) and read the larger frame as a register-allocation problem. Casts to rows,
`((u8 (*)[2]) &T)[i][1]`, on a table declared as one word score 2739 where the declared row array is exact; the
same cast to a record, `((Rec *) &T)[i].state`, is exact. Why the two casts differ was not traced.

What is controlled evidence and what is one function: the undo steps above are controlled on this one function. That
loop.c is what hoists the `lui` follows from the goto and do/while pair, not from a pass dump.

Repair: no library family writes it (1,629 children of the saved best and 2,021 of its do/while form, none below 447);
it is on the repair list as `stepped_cursors_record_index`.
