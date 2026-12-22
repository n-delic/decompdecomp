---
title: IDO -g3 -O1 menu and HUD code: one-case switch reloads, chained colour stores, comparison operand order
kind: finding
compiler: ido-5.3 / ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

Eight menu, HUD and sprite functions of an N64 racing game (248 to 656 instructions). Each overlay unit uses the
compiler the compiler map gives it (ido-5.3 or ido-7.1), always with `-g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul -woff 649,838,712`. Without `-g3` the same C scores in the hundreds: every local lives in the frame
and is reloaded. All eight are matched. They were written by hand from the target and the matched neighbours' types,
not from the m2c draft.

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge (`fast_judge.py`) for every score.
- **A list walk is `for (;;) { if (!x) break; ...; i++; }`.** IDO -O1 turns `while (x)` into a guarded do-while.
  The target tests at the top and branches back with `b`, which only the for-ever form gives (1420 as `while` -> 0).
  `goto_backward_loop` already makes this from m2c's goto form.
- **A member test against 0 that reloads the pointer is a one-case `switch`.** `if (p->f == 0) { S }` keeps the
  pointer's register into `S`. The target reloads it from the frame at the arm's first store, because IDO forgets
  registers at a `case` label (415 -> 0). Rule `if_zero_one_case_switch` (decomp-repair #4402).
- **Colour bytes stored as one chain.** In a `switch` case, `N.r = N.g = N.b = 0x40;` puts the `sb` of `b` after the
  next `lui`, where the target has it. The two statements `N.b = 0x40; N.r = N.g = N.b;` put it one slot earlier
  (1560 -> 0). Outside a switch, in a straight run, the split form was exact in another function. The existing rule
  `store_then_chain_fold` makes the chain.
- **Floating-point comparisons in the operand order the target loads.** `a > b` loads `a` first and emits
  `c.lt.s b, a`. `!(a >= b)` loads `a` first and emits `c.le.s b, a` with `bc1t`. Two plain `if` tests and two tests
  under `!` written the other way scored 1041 with the statement order also wrong, and 440 with only the
  comparisons wrong. `relational_operand_mirror` alone stops at 64, because it does not reach under `!`. Rule
  `negated_relation_operand_mirror` (decomp-repair #4411) and it together reach 0.
- **Statement order around zeroed counters follows the target's stores.** `sp30 = *arg0; sp2C = 0;` and
  `sp78 += h * sp60; sp3C = 0;` (the target's `sw $zero` comes after the other loads) were worth about 600 of the
  1041.
- **A gap in the frame is an unused local.** An unused `s16` declared where the target's frame has an unused word
  moved every slot into place (3 -> 0).
- **A jump table in an overlay** is read from the ROM at the overlay's own offset: the table address minus the
  function's real VRAM, plus its ROM offset. Empty cases (`case 4: case 5: case 6: break;`) are needed for the table's
  shape. m2c drafts of these functions lacked the table ("jump table's data is not in the project").
- **The judge placed a literal double by the wrong half** when IDO loads its low word first after a sum (`%hi`
  named after the neighbouring literal). decompdecomp #7975 fixed the judge. Until the app runs it, naming the
  doubles as externs (`extern f64 D_...;`) is scaffolding that matches in the running app.

Failed experiments that would otherwise be repeated:

- `if (!p->f)` and an empty `else` arm do not move the reload. The one-case switch, or
  `if (p->f != 0) {} else { S }`, does.
- Without `-g3`, or at `-O2`, these units never got close.

What is controlled evidence and what is one function:

Each item was measured on one function by changing only that construct, with the judge's score before and after.
The comparison operand order is controlled: the same C with only the four comparisons changed. The colour-chain
item is one function. Another function had the split form exact, so treat it as "try both".
