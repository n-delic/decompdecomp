---
title: an IDO -O1 player-join routine, a three-case ladder that is a switch and $s0/$s1 values nobody declared
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: a 266-instruction N64 routine that names a computer player from a random, unused table row
or joins a stored one, by a masked byte's value (0xB, 0xC or 0xD). The saved best held 2450 through several agents, who
worked on the extra argument reloads; m2c's `if (v != A) { if (v != B) { if (v == C) {..} } else {..} } else {..}`
inside a search's `do { } while (0)` was the real difference.

The edits, each scored by the exact judge on top of the ones above it (start 2450):

| edit | score |
|---|---|
| the ladder as `switch (p->b & 0xF)`, arms in the order C, A, B, the `do { } while (0)` gone | 741 |
| two stray trailing call arguments dropped | 531 |
| `T + ((col * 4) + (Row * 0x24))` with the row's product first (or `char *T[][9]`, `T[Row][col]`) | 357 |
| the `register` locals' values written where they are used | 220 |
| the two unread `register s32` declarations dropped | 0 |

What each decides at -O1:

- The arms' order is in the target's labels: `beq A; beq B; bne C` falls into C's arm, so C's arm is the first in the
  source, and the other two follow in the order of their labels.
- A switch's value needs no local: `andi $t3, $s0, 0xF; move $s0, $t3` is the compiler's own copy.
- Three more values wait in `$s0`/`$s1` with no declared local: the call result and the divisor of
  `x = f(0, 0xFF) % ((G < 7) ? 7 : 9);`, the old value's test in `if (G-- == 0)`, and a call's result inside another call's
  arguments, scaled too (`g(p, q, f(r) * 0x78)`). Declared, they take frame homes and other saved registers.

Edits that mislead alone: from 357, the remainder is 445, the counter test 367 and the scaled call argument 372; only
the plain call argument improves (307). All four give 220, and 0 needs the declarations gone too. Dropping the stray
arguments first scores worse (2535), though both are wrong. Left out of the exact source, the stray arguments cost 200,
the `do { } while (0)` 470.

The library had none of this to offer: 1,482 children of the saved best, none better. Now it reaches 0 from it by itself:
decomp-repair `nested_ne_three_case_switch`, `call_arity_from_registers` (twice), `row_product_before_column_index`,
`saved_call_result_argument_inline` (extended) and `unread_register_local_drop` (RetroReversing/decomp-repair#4177).

One function; the scores are measured, the compiler's reasons are read from its output, not its source.
