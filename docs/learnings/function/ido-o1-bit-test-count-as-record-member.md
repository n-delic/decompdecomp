---
title: IDO -O1, a bit test loads the mask byte first only when the shift's count is a record member read
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

- A 382-instruction N64 state handler, `ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. The saved best was at
  725 after some 150 attempts: 105 register rows from one bit test down, an extra `sh $t4, 0x1a($sp)` and an extra `b`.
- The target reads the count once (`lh $t5, 0($t4)`), keeps it over the `beqz` and stores and passes it from `$t5`, and
  the mask byte (`lbu $t2`) has an earlier temporary than the pointer (`$t4`): the mask is evaluated first.

The source changes, each on its own from the best (725), then removed from the exact source:

| change | alone | without it |
|---|---|---|
| no `s16` local: `if (F & (1 << ((R *) G)->m0)) { S = *(s16 *) G; r = f(p, S); ... }` | 405 | 465 |
| `8 * (x * 23)` as `x * 0xB8` (or `x * (8 * 23)`) in one of three equal table offsets | 580 | 335 |
| an inner else's `goto L;` into the outer else written as the fall-through, the other path `return`ing | 625 | 100 |
| the second bit test `(1 << S) & F2` as `F2 & (1 << S)`, like the first | 730 | 45 |

- All four: 725 -> 0 (`fast_judge.py`, then the app's judge: byte-identical).

The rule:

- ugen at -O1 evaluates `F & (1 << *(s16 *) G)` count first and `F & (1 << G->m0)` mask first. A fourteen-shape probe agrees:
  a plain global, a global record's member and a member through a record pointer (`Q->i`) give the mask first; a dereferenced
  `short *`, `P[0]` and a table element give the count first. Casts of the mask, `!= 0`, exchanged operands and
  a comma expression do not change it.
- Temporaries are handed out in rotation through the whole function, so one early swap renames every later register: count the
  order in which the target's temporaries first appear, not the rows.
- A value read through a pointer or just stored to a global stays in its register over a fall-through, so a local for it is not
  needed; a `s16` local adds its `sh` home.
- IDO expands `8 * (x * 23)` into the same instructions as `x * 0xB8` but takes another temporary for the outer multiply.

Repairs: decomp-repair #4064, `bit_test_first_member` (extended), `constant_factor_product_join`, `else_goto_into_outer_else`,
`bit_test_operand_commute`. Run greedily on the saved best they give 405, 145, 45, 0.

What did not work, so nobody repeats it:

- Reading the count again in the call's argument (`f(p, *(s16 *) G)`): 1145, the store to the global kills it. Pass the global.
- The mask as `((u8 *) &F)[0]`, `volatile` or an array: the address gets its own `addiu` (1005 to 2510).
