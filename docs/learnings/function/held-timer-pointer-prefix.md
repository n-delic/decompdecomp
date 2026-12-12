---
title: A countdown timer held through a pointer for three statements, then read by name (2756 -> 1221)
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 1,453-instruction N64 player-movement function (SN64 GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb -mhard-float`) decrements
a `s16` global countdown timer: `if (T < 0) T++; if (T > 0) T--; if (T == 0x17 && ...) T = 0x18;`. The target
loads the timer's address once (`lui/addiu $a0`) and does every `lh`/`sh` through `0($a0)`. Several statements later,
a condition `... && T == 0` reads the timer by name again (`lui $v0; lh %lo(T)($v0)`).

The source change, and the measured result before and after (scores, the judge used):

The three update statements were wrapped in a block, `{ s16 *timer = &T; ... }`, with every use written as
`*timer`. The later `&& T == 0` was left reading the timer by name. With the fast judge, which agrees with the app's
judge, the score went from 2756 to 1221 on the hand-written source. Wrapping the later test as well scored 1471.
After further edits (a `goto` for the attack test that followed), the function reached 100 in the app.
`block_held_pointer` already had this rewrite but offered nothing for this function, for two reasons. Its
address-of check `&\s*T` matched the second half of `&& T`. It also wrapped only the whole run of statements naming
the global, never a shorter one. decomp-repair#3143 fixes both: the three-statement child scores 1221 here.

Failed experiments that would otherwise be repeated:

- In the same function, a single spilled-limit reload remains: the target reloads `turnLimit` from its stack slot
  before the first arm's clamp compare, but our build reuses the value still in its register from the store just
  before. These had no effect: moving `turnLimit = 0x80` (before or after the call, before or after the angle
  difference), declaring it elsewhere, spelling the compare as `turnLimit < diff` or `diff < 0x601`, and moving
  `t = p->targetAngle`. Comparing against a separate variable is wrong, because that variable lands in a saved
  register.
- `func_80035944` is unprototyped. Its call was given `p->z` as a third argument. Dropping that argument (the
  target reloads `z` into `$a2` itself) fixed the `prev = pos` copy schedule (235 -> 140). A struct copy
  `p->prev = p->pos` scored worse (565).

What is controlled evidence and what is one function:

One function. The `&&` false positive is a plain bug with a unit test. The shorter runs are offered after the
module's existing children and change no golden output.
