---
title: m2c's carried difference, a walk's reset inside its guard and copies in || operands are three edits that only reach 0 together (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc (KMC GCC 2.7.2) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

## Symptom

A 194-instruction N64 object-tree walker: it walks a linked list of records, calls a lookup with two address-taken
outputs (`type`, `id`), copies a position to a global, adjusts it by an anchor record when `type` is 1, 2 or 3, spawns a
slot when `type` is not 4 or 5 (and `playerCount < 2 || type != 1`), then walks the list again recursing into each child.
The saved best was the m2c draft at 665. Its rows: a `lhu` where the target has `lw` from a table record, an extra
`lw $v1, 0x18($sp)` before the `type != 1` test, `found` copied into `$a0`/`$s1` where the target copies it into `$v0`
in both branches' delay slots (`bnez; move $v0, $s1`), and a `bnel` closing the first walk where the target has `bnez`.

## Source change and measured result

Isolated judge (`fast_judge.py`, the app's own), each edit on top of the previous, from the saved best:

| edit | score |
| --- | --- |
| saved best (m2c draft) | 665 |
| R: table record `typedef struct { u16 f0; u8 pad[54]; }` -> a pointer member, pad 52 | 465 |
| A: m2c's carried `var_v0 = sp18 - 4` (in an `\|\|` comma and at the arm's end) dropped; the later test reads `(u32) (sp18 - 4) >= 2U` again | 340 |
| E: `var_s0 = arg0;` moved from the end of the first walk's guard to after its brace | 330 |
| C: m2c's `temp_v0` (the lookup's result and the next node) split into two locals | 315 |
| B: `(p = found, (C1)) \|\| (p = found, (C2))` written `(C1) \|\| (C2)` with `p = found;` first in the body | 0 |

From the 465 state every subset of A, B, C, E was judged (one worker): B alone is worse (655), E alone 455, C alone 650;
only A+B+C+E gives 0 (the copy `var_a0 = var_s0;` m2c puts at the loop's top changes nothing either way). The greedy
order above improves at every step. The app recorded 0 with a clean rewrite of the same program (a typed record,
`type == 4 || type == 5`, `while` loops, the next node as a ternary): 715 with the lookup's result in an `s16` local,
315 once it was `s32`, 0 with `p = found; if (p == NULL) p = obj;` (or the result written straight in the call as
`found != NULL ? found : obj`, also 0).

## Why (hypotheses, from the rows)

- A: `type` is address-taken, so GCC reloads it after the arm's float stores; the reload's register (`$v1`) is still
  holding it at the `type != 1` test. m2c's `var_v0` is a pseudo of its own that lives across the arm, and the later
  `sp18` read gets a new load.
- E: inside the guard the reset is a copy in the loop's exit block, and reorg fills the back branch's slot with it as a
  `bnel` (annulled when the loop exits); after the guard it is a join copy and the slot takes `move $a0, $s0`.
- B: the comma copies are in the branch blocks before the tests, so the copy is made once into its own register;
  in the body it is one copy at the join that reorg duplicates into both delay slots.

## The permuter

decomp-repair #4208 adds the rules `carried_difference_comma_reread` (A), `guarded_walk_reset_after_guard` (E) and
`or_comma_copy_into_body` (B); R is the rule `slot_record_word_member` and C the module `split_integer_phase`, both
already on decomp-repair main but not in the app's pinned v0.6.716. A greedy chain over the current library's modules
and rules with the three added reaches 0 from the saved best in those five steps.

What is controlled evidence and what is one function: one function; the subset table and the chain are controlled
(same source, one judge). The compiler reasons are read from the rows, not the compiler's dumps.
