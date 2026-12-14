---
title: SN 2.8.1 switch handler with signed remainders spelled out and a goto join through locals
kind: function
compiler: SN 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

An 82-instruction menu/event handler: a `switch` on a message code through a jump table, two arms that read a
byte from one of two tables at `p->x40` (when non-zero) and call a setter then a refresh, two arms that call the
setter with `rotation[(order[p->x40] + 1) % 4]` and `rotation[(order[p->x40] + 3) % 4]`, and three one-call arms.
The target's signed remainder is `bgez t; move a1,t; addiu a1,base,n-1+c; andi v0,a1,0x1fc; subu v0,t,v0` with the
table base built (`lui; addiu $a2`) before the branch, and both remainder arms cross-jumped into one tail.

The saved best (515, from m2c and an earlier search) spelled the remainder out with locals and `+=` steps
(`t = b; t += 1; v = t; if (t < 0) { v = b; v += 4; } ... *((t - (v & 0x1FC)) + rotation)`) and joined the two
table arms through `join_arg = arg0; var_v0 = table; goto block_6;`.

The source change, and the measured result before and after (scores, the judge used):

Each with fast_judge (the app's judge), then confirmed exact by the app's `compile_and_diff`:

- saved best: 515.
- remainders written `rotation[(b + 1) % 4]` / `rotation[(b + 3) % 4]` (temps, copy and guard dropped): 5. The one
  remaining row is the operand order of the join's `addu` (`*(i + var_v0)` puts the register table second).
- then the goto join written as the tail in each arm with the parked values substituted
  (`func(arg0, *(i + table_a), 1); refresh(arg0); break;`): 0. Cross-jumping still merges the call tails.
- plain C written from the target (`table[i]`, `rotation[(order[p->x40] + 1) % 4]`, no temporaries): 0 directly.

Permuter (decomp-repair #3300): `signed_pow2_mod_collapse` now also reads the masked form (`t - (v & M)` with the bias from the base or
from `t`) and writes `table[(base + c) % n]`; the new family `goto_join_value_inline` copies a switch-arm goto tail
into each arm with its join locals substituted and also offers the combined child with the remainders collapsed,
which scores 0 from the saved best (`decomprepair propose best.c --only goto_join_value_inline`, then fast_judge: children 0 and 510).

Failed experiments that would otherwise be repeated:

- The remainder alone written as `*(((b + 1) % 4) + rotation)` (pointer + table): 525; the table must be indexed
  (`rotation[...]`) for the base to be built before the branch.
- Keeping the locals and only replacing the use with `t % 4` (t still built by `t = b; t += 1;`): 1200 to 2680.
- `goto_arm_tail_inline` (tail copied, join locals kept): 510 from the best, 310 after the remainder fix.

What is controlled evidence and what is one function:

One function. The 515 -> 5 -> 0 steps are controlled (each edit undone moves the score back) on that function.
