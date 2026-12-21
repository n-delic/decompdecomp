---
title: IDO -mips1 splits a double constant around other instructions, and m2c writes 0.0 or an unset register
kind: finding
compiler: IDO 5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-21
---

Under `-mips1` a double literal is two word moves, the odd register's half first: `mtc1 $at, $f7` ... `mtc1 $zero, $f6`, with
instructions of the same statement (a `lw`, a `lwc1`, the previous store) between them. m2c then loses one half:

- the low half only: it writes `0.0`, which is a wrong program. A 78-instruction menu routine had `if (0.0 <= (f64) p->x) p->x = 20.0f;`
  where the target's pair is `lui $at, 0x4034` with a zero low half, 20.0. `>= 20.0` alone took it from 265 to 0.
- nothing: it reads `f32 unset_f9`. A 96-instruction car-state routine compared `(f64) p->x < unset_f9` where the target has
  `mtc1 $zero, $f9` ... `mtc1 $zero, $f8`: `< 0.0` with the local dropped took it from 575 to 22, and an unused `s32 pad[4]` for the
  frame to 0.

Read the constant from the target whenever a draft compares a double with 0.0 and the listing has a `lui $at, 0x40xx` before the
`c.le.d`. decomp-repair rule `split_double_zero_unset` writes the zero case; a non-zero constant needs the value computed from the
target (repair request 1797882815-f2db).

Both scores are the app's judge, IDO 5.3 and 7.1 alike. Two functions; how m2c loses the pair is read from its output, not its code.
