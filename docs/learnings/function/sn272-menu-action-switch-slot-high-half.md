---
title: a bare 0x800E0000 in m2c's arm is a branch slot's half of the other arm's address, and the equal arms are one || test
kind: function
compiler: sn-n64-272-0006 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 220-instruction N64 menu action: it works out the selected record, then a four-case switch on the menu's mode copies the
record's name into a message and picks the next menu. It is the game's own code. The saved best had stayed at 4525 under
build 0004 (2465 under 0006) after 56 attempts. It held `next = (T *)0x800E0000;` in one arm and had lost one of the
tests on the call's result.

The source change, and the measured result before and after (scores, the judge used):

A plain rewrite from the target scored 730 under 0006 at the first compile, and an unsigned switch made it 0 (4275 under
0004). Each row is the finished source with one thing undone, judged with the app's judge under 0006:

| undone | score |
|---|---|
| `switch ((u32) mode)` as `switch (mode)` (the target has no `slti` in its compare tree) | 730 |
| `r == 3 \|\| r == 4 \|\| r == 6 \|\| r == 0xA` as separate arms with the same body, m2c's nesting | 1320 |
| the same as a flat `else if` chain | 2160 |
| nested arms, and `0x800E0000` in the `r == 6` arm | 1720 |
| the member `T[i].name` through the second symbol the target names, `D_name + i * 0x38` | 1290 |
| an argument for the callee whose `$a0` is only a `lui` in the branch's slot before it | 500 |
| `base + row` for `row + base` in the two index sums | 350 |

- `beq $v1, $v0, .L; lui $v0, (0x800E0000 >> 16)` followed by `lui $v0, %hi(SYM); .L:` and a later
  `addiu $v0, $v0, %lo(SYM)`: the delay slot holds a copy of the label's own first instruction, so this arm is `&SYM` too.
- A `lui $a0, %hi(STRING)` in a branch's slot, with no `addiu` before the next `jal`, belongs to the other side of the
  branch. The call takes no argument.
- A symbol 0x20 past a record table is a member of its records: the target folds the member's address to that symbol.
- From m2c's draft the last step is the record in the declaration: `((Rec *) &T)[i].name` over an `s32` extern is 410,
  `extern Rec T[];` is 0.

decomp-repair: the new rules `branch_slot_high_half_symbol` (1720 -> 0, 2580 -> 0 on the flat chain) and
`equal_arms_or_condition` (1320 -> 0, 2160 -> 0); already there, `unsigned_switch` (730 -> 0), `commute_factor` twice
(350 -> 0) and `call_no_argument_registers_set` (500 -> 0).

Failed experiments that would otherwise be repeated:

- Replacing only the literal in the saved best: 2805 from 2465. It is the right value, but it pays only once the arms
  are one test.
- `const` on the global index (a repair search added it for 75 points from the draft): 685 with the rest finished, 0 without.

What is controlled evidence and what is one function:

One function. Each undone row was judged separately; the rules' gains start from those undone sources, not from the saved best.
