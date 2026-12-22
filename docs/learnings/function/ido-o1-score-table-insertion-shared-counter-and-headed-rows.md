---
title: an IDO -O1 score-table update, exact from typed records, with six scoped counters that were one local
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: a 927-instruction N64 routine that adds a game's result to a player's totals and, by game
mode, inserts it into a five-row table of the player's own and one of the save data's (shift the rows down, copy an
eight-byte name, store the fields), three times over with other offsets. The saved best held 4534 (isolated judge) after
some thirty attempts; its notes blamed the frame and a register local.

Written once from the target's assembly with typed records, plain `for` loops with a `break` and two `switch`es, the first
compile judged 817. Then the two lookups that ask "is this time shorter?" with the row's value on the left:

| edit | score |
|---|---|
| typed rewrite | 817 |
| `row > time` for `time < row` in the player's table | 495 |
| the same in the save data's table | 0 |

From the saved best, each step as a decomp-repair rule (PR #4484) or an existing family, in this order:

| rule or family | score |
|---|---|
| saved best | 4534 |
| `block_locals_one_outer_local` | 4555 (4200 -> 3905 with the switch's selector read directly) |
| `nested_ne_expression_switch`, its new `default:` site | 3962 |
| `headed_byte_row_record_element` | 3292 |
| `call_operand_load_inline` (the selector's `register` copy and a local holding 0) | 2773 |
| `unmentioned_scalar_locals_drop` | 2237 |
| `ido_sp_declaration_order` | 2028 |
| `commute_factor`, twice (`*(i + p)` as `*(p + i)`) | 1463, 817 |
| `conjunct_relational_mirror`, then `relational_operand_mirror` | 495, 0 |

What each decides at -O1:

- `s32 n = 3;` in each of six sibling blocks takes six frame words; the target counts in one slot (`sw $t2, 0x34($sp)`
  everywhere), so it was one local of the function. A declared scalar nobody names takes a word too.
- `$s0` saved in a function with no `register` local is a `switch`'s value (`lbu $s0, %lo(G)($s0); beqz $s0`). A
  `register` copy of the selector takes `$s0` first and pushes the switch to `$s1`: read the global in the `switch`.
- `andi $t0, $s0, 0xF; or $s0, $t0, $zero; beq; bne` and three arms, the last one shared by every other value, is a
  `switch` on the masked field with a `default:`, though m2c writes nested `if`s with a `return`.
- A row behind a header, `(G + i * 0x18) + 0xF0C`, adds the scaled index first; a record's element adds the base first.
- `sltu $at, $t7, $t0` is the same instruction for `a < b` and `b > a`, but the side written first is loaded first: which
  load comes first in the target says which was written first.

Not needed for the match: `for` loops in place of the saved best's labels and `goto`s (they judge the same here).
