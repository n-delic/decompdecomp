---
title: IDO -O1 `move $s0` before a compare is a switch on a masked field; a bit test reads a record's first member
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 329-instruction N64 end-of-game statistics routine, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul`. The saved best stood at 475 through many sessions with one missing instruction, `move $s0, $t5`, and
75 register rows after and before it. Notes looked for a value the game keeps in a local.

The source change, and the measured result before and after (scores, the judge used):

Each step on the one before (`fast_judge.py`; the last also by the app's `compile_and_diff`):

| Step | Score |
| --- | --- |
| saved best | 475 |
| `if ((p->b & 0xF) != 0xC) { if ((p->b & 0xF) == 0xD) { d } } else { c }` as `switch (p->b & 0xF) { case 0xD: d break; case 0xC: c break; }` | 360 |
| a search's `((0, G))` as `G` | 345 |
| `if (*(u32 *) ((p + (i * 4)) + 8) >= N) { *(u32 *) (((i * 4) + p) + 8) = M; }` as `((u32 *) (p + 8))[i]` in both places | 200 |
| `(1 << i) & (*G)` as `(1 << i) & ((struct { s32 m0; } *) G)->m0` | 95 |
| `((i * 4) + p) + 0x3C` as `(p + (i * 4)) + 0x3C` | 55 |
| `G2 = (1 << i) \| G2` as `G2 = G2 \| (1 << i)` | 0 |

- **`andi $t5, $s0, 0xF; move $s0, $t5; beq $s0, $at, ...` is a `switch` on an expression.** The value is computed once
  and kept in `$s0`; the two cases are tested in value order (0xC, 0xD) while the arms stay in source order (0xD first).
  An `if` pair compares the `andi`'s own temporary and has no `move`.
- **A register row that starts at an `and` with a shifted one:** the target has `and $t9, $t7(shift), $t6(word)`, ours the
  word first. Reading the word as a record's member gives the target's order. This is the difference between
  `*G` on an `s32 *` and a member at offset 0, though the load is the same instruction.
- **A store in an `if` arm through the address the test built** (`lw $t6, 8($t1); ...; sw $t8, 8($t1)`) needs the
  same spelling at both places; the subscript loads the base first.

decomp-repair has the steps as rules `nested_ne_expression_switch`, `zero_comma_global_drop`,
`tested_word_store_subscript` and `bit_test_first_member`, plus the older `commute_factor`. The last step belongs to
`or_operand_commute`, which gave no child here because it refuses any function that holds a string literal or a comment
(on the repair list).

Failed experiments that would otherwise be repeated:

- On the 475 source, every step but the `switch` is worse alone: `((0, G))` dropped 1146, the member read 505, the
  test's subscript 915, the store's 895, the `0x3C` address 490, the `|` 495. All of them without the `switch`: 1078.
- After the `switch`, the store's subscript without the test's is 755 (from 345).
- For the bit test (155 with everything else fixed): the operands exchanged, `!= 0`, `1U`, `G[0]`, `*(G + 0)`, `(s32 *) G`,
  and `(s32 *) ((u8 *) G + 0)` all stay 155; `(*G >> i) & 1` is 865.
- A `u8` cast on the switch value is 460 (from 155); a `default: break;` changes nothing.
- `prove_chain.py --families all` stopped at its cap of 400 children with no step from 475.

What is controlled evidence and what is one function:

One function, verified by the app's judge. The scores above are controlled (one edit at a time on the same compiler and
flags). Why a member read changes the order of the operands is not known; only the output was seen.
