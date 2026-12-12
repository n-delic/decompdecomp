---
title: A function-wide field variable frees the list register, but three RNG-offset call args then need an early single-set shift
kind: experiment
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

An N64 pickup-scan loop (587 instructions, SN64 GCC 2.7.2, the function's own profile `sn-n64-272-0001`). It walks a
16-byte object list with two pointers: `$s3` on `obj->x` and a strength-reduced giv `$s0 = list + 8` on `obj->y`.
Several case blocks spawn an effect with `func(x << 5 + (rng() - 0x80) * 16, y << 5 + (rng() - 0x80) * 8 - 0x800,
z << 5 + ..., 0x71, 0x17)`, each reading `obj->y` again after the RNG pointer store (`D_rng = random + 1`, which may
alias). The saved best (40) is 8 register rows, all in the entry: the target loads the list pointer into `$t1` and the
player base into `$a1`; ours has `$a1` and `$a2`.

Why the entry is wrong (global.c, read from the pinned source and the `-dg` dumps):
- Every block-local `lw rX, 0($s0)` whose pseudo local-alloc puts in a hard register gives the giv that register as a
  preference: `set_preference` strips the `mem` and prefers the address register.
- `expand_preferences` merges the giv's preferences into the list pseudo, because the giv's init
  `s0 = list + 8` carries the list's `REG_DEAD` and the two don't conflict.
- The list then prefers `{$a1, $t1}`. `find_reg` tries preferences in register order, so it takes `$a1`. The base is
  allocated later; it has the lower priority because its `REG_EQUIV` constant doubles its live length. It falls to
  `$a2`.
- `regs_someone_prefers` cannot help here. It drops the registers the allocno itself prefers, so the base never makes
  the list skip `$a1`.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (`fast_judge.py`), nothing submitted:
- A function-wide `s32 yy` (and `xx`) read in the 0x14, the AE70-call and the 0x30 RNG blocks makes those loads global
  pseudos. They then give no preference, the list drops `$a1` and takes `$t1`, the base gets `$a1`, and all 8 entry rows
  match. The 0x14 and AE70 blocks stay exact. The 0x30 RNG block breaks; the best measured is 65 (11 rows in that block).
  The library's `block_local_function_scope` family already makes this rewrite when the blocks each declare the same
  `TYPE name = ...;`.
- In that block the target has x in `$a0`, the randomX chain in `$t0`, y and its shift in `$a1`, the randomY chain in
  `$t1`, z in `$t2` and the randomZ chain in `$a2`. Under local-alloc this needs:
  - (R1) an `$a1` quantity live while randomX lives. That is only the shift `ys = yy << 5` tied to the add
    `yA = ys + rY`, which gets `$a1` from `a1 = yA - 0x800`. So the shift must come before the x add in sched1's order.
  - (R2) randomX allocated before randomY. Their refs are equal, so randomX's life
    (`lbu` to the x add) must not be longer than randomY's. The `lbu`s are pinned by the RNG stores, so the x add must
    come before the y add.
  - (R3) x beats the randomX chain for the `$a0` suggestion.
- sched1 cannot produce R1 and R2 together. The x add is combined into the `$a0` argument copy, so its luid is the
  highest. The y add (priority 5, like the x add) only goes after it when `adjust_priority` boosts it: its destination
  is set once. Then the single-set shift it uses is boosted the moment the add is scheduled, so it lands right before
  the add and after the x add, and R1 fails. With the shift set twice (`yArg = yy << 5; yArg += rY`) neither is boosted
  and the luid tie puts the x add last, so R2 fails.
- Measured: y-add form with `- 0x800` in the call argument (`yArg - 0x800`): R2 and R3 hold, x is in `$a0` and the
  RNG/y order is right, but randomX takes `$a1` (285). y shifted in place on the global (`yy <<= 5`): randomY takes
  `$a1` because the add's first operand is global, so the add ties to the randomY chain (270). `y = yy; y <<= 5;`: cse
  propagates the copy, so the shift is set once again (285). Reusing `yArg` for the shift (y2 form): 170, and 65 with
  `yArg -= 0x800` as its own statement (the 65 family: the x add placed after the y add, randomY outranks randomX by
  life).

Failed experiments that would otherwise be repeated:

All on the global-yy source: about 1,900 statement-order and spelling grids over the x, y and z forms (x global, y
in place, y copy, a separate `-0x800`, the arg `yArg - 0x800`, the z forms), randomX/randomY declared `u8`, `s16`, `u16`,
`s32` or `u32` (all 65 on the best order), `do { } while (0)` around the first RNG step (1240+), randomX or xArg
function-wide (285-320), `register ... asm("$5")` (the judge refuses inline assembly), reordering the entry so the base
loads late (cse then bases on `.y` and breaks the entry, 1156), and the `gcc-2.7.2-kmc` and `sn-n64-281` profiles
(5000+). prove_chain (`--families all`) found no improving child from 40 (600 judged) or from 65 (1,200 judged).
Earlier agents report about 6,000 candidates and a best global-y of 65 too.

What is controlled evidence and what is one function:

One function. The preference chain is read from global.c and the greg dump (`90 preferences: 5 9`). The scheduler
rules are read from sched.c and confirmed by the `.sched` ready-list traces (`7f000001` is the boost; the luid tie
picks the `$a0` copy). The R1-R3 requirements are a local-alloc reading checked against the dumps of the 285 and 270
variants, not proven on a match. A spelling that makes the y shift set twice without an extra instruction, and without
cse folding it, is what is missing. A copy from a narrower type works for a byte (`shift_term_staged_local`), but this
value is a full `lw`.
