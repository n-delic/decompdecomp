---
title: IDO switch subject read through an unsigned view; HUD index shapes (reversed walk, per-player byte tables, scalar store)
kind: finding
compiler: IDO 5.3 / 7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

Four HUD and menu functions of one N64 racing game (1240 to 1406 instructions), IDO -g3 -O1 -mips1 with the
project's usual rest of the flags. Two are ido-5.3 (the compiler map), one ido-7.1 (its matched neighbour's
profile), one exact under both. All were written fresh in their matched neighbours' style (`M2C_FIELD`, an
`R(base, i, T, off)` macro for `i * 0x2C + base` records), not from m2c's drafts, which had no jump tables.

The source change, and the measured result before and after (scores, the judge used, `fast_judge`):

- A `switch` whose subject the target loads with `lhu` straight into the jump table's `sltiu $at, $tN, 5`, from a
  table the rest of the function reads with `lh` (an `s16` array used as an index elsewhere). `switch ((u16)D[k][j])`
  gives `lh` + `andi 0xFFFF` (3765 over ten switches); reading the lvalue through an unsigned view,
  `switch (*(u16 *)&D[k][j])`, gives `lhu` (0). decomp-repair rule `switch_cast_subject_unsigned_view` (also `(u8)` and
  `lbu`).
- A loop that walks a record array backwards: the target computes `negu $t0, i`, multiplies by the stride and adds
  the last element's offset in the access (`lwc1 $f4, 0x114($t3)`, 0x114 = 6 * 0x2C + 0xC). Source:
  `R(B0, 6 - i, f32, 0xC)`; IDO folds `(6 - i) * 0x2C + 0xC` into `-i * 0x2C` plus 0x114.
- Jump-table case labels follow the target's linked table, not the m2c draft's order of bodies: with every
  instruction exact the judge printed only the linked-table difference (case k -> body), and relabelling the
  cases 3, 2, 1, 0, 5, 4 in body order gave 0. The family `linked_switch_labels` (jump_table_label_cases) does this.
- A byte store with `lui $at` / `sb ..., %lo(SYM)($at)` (no base register) is a scalar global (`extern u8 D;`
  then `D = v;`); `D[0] = v` and `M2C_FIELD(D0, u8 *, 0x23)` keep the address in a register (`addiu` then
  `sb 0x23($tN)`). Together with closing an `if` that the target ends after one store (7775 -> 3765).
- ido-5.3, a function on one big `u8 *m` record: per-player byte tables indexed by a byte of the record
  (`*(s8 *)(m + sel + 0xDE3)`) computed `m + sel` once only when written as members of a struct view of the record
  (`((Hud *)m)->aDE3[sel]`, arrays declared at their offsets): 2055 -> 475, then the same for the third table, 0.
  Commuted operands where IDO 5.3 keeps source order: `(a + b)` and `x * call()` written as the target's operand
  order (6618 -> 3220).

Failed experiments that would otherwise be repeated:

- `(u16)` casts on the switch subject, `switch (x & 0xFFFF)`: both `lh` + `andi`.
- For the HUD record: `F(s8, 0xDE3 + sel)`, a typed array macro `((T *)(m + off))[i]`: no change or worse (2655); only
  the struct view shared the `m + sel` address.
- In a load whose index is `table + player * 2 + offs[sel]`, the target adds `player * 2` before the table term; IDO
  (7.1 and 5.3, -O1) always puts the table term first in a load's index sum whatever the source order (store indices
  follow the source). Not solved (775 left of 146996 in one colour-cycling function).

What is controlled evidence and what is one function:

The switch rule is controlled: the rule's child of the C before the fix judges 0, the C without the shape gets no
child. The rest is one function each, verified by the judge (all four recorded as matched).
