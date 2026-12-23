---
title: IDO 5.3 -O2, terms that leave no instruction (a product with a zero row, a repeated load, an early definition) decide registers and spill slots
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm
evidence: controlled
date: 2026-12-23
---

Four near-matches of one N64 game (two textured strip drawers of 422 and 479 instructions, a 221-instruction texture
shrinker, a 426-instruction input builder) had the target's instructions and only register, spill-slot or one-branch
rows left. Each was closed by a source term that the compiler folds or shares, so the assembly doesn't name it. The
score before is the exact source with only that one term undone (fast_judge.py); every exact source was then accepted
by the app as a per-function profile.

- **A product with a variable known to be zero.** A sprite drawer sends a whole image in one branch and rows of it in
  the other. The first branch's call is also `draw(tex + row * width, ...)`, with `row = 0` set earlier: the product
  folds away, but it moves `tex` from a callee-saved register (`$s2`) to `$t2`, and the rest follows. `draw(tex, ...)`
  there: 1910; exact: 0. When two branches are copies of one block, write the general expression in both.
- **Which copy of a value an expression reads.** A field loaded into a local and used again in the same block
  (`top = list->y1; ... row = list->y1 + K - ...`): the target adds the register just loaded and spills the local.
  `row = top + K` gives the local a register that belongs to another one: 6350.
- **A repeated load written out again.** `src = table[i]; ... in = (u8 *)table[i];` just before the copy call: the
  shared load gets a register of its own (`$t2`) beside `src` (`$s1`), and the spilled `in` comes back in a third.
  `in = (u8 *)src`: 321.
- **Where a value is first computed.** `width = p->w; limit = 0x800 / width;` before the values that follow, not just
  before the test that uses `limit`: 14, spill slots only. The slots of expression temporaries follow the order in
  which IDO gives up on them, not the declaration order, so no pad moves one of them alone.
- **A second flag read before the first test.** `i = k[11]; if (k[10]) look = v; if (i) look = -v;`: the target
  loads both halfwords before the first branch. Testing `k[11]` in place gives a `beql` with the load in its slot: 535.
- **A flat table instead of a two-dimensional one.** `k = &tab[p * 24]` against `k = tab[p]`: 1440, every
  temporary (`$t6`, `$t7`, `$t9`) shifted by one.

What did not help: a dead use of the value (`if (tex) {}`) moves it earlier in the colouring but still to a
callee-saved register (2684 against 2621); its type (`u32`, `u8 *`), `register`, prototypes of the callees, and
about 1,800 combinations of loop form, statement order and declaration order around it.

How the slots were found: the score hardly moves when only slots differ, so the search compared the slot each target
spill maps to in the candidate (the rows of `fast_judge.Judge.rows`) and minimised how many were wrong, ignoring the
score. That closed in a minute what the score had not in several searches. The last 60-90 points of the two drawers
were line breaks only (see `ido-as1-line-numbers-order-same-line-stores`).
