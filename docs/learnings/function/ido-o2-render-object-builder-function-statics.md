---
title: IDO -O2 render-object display-list builder, 1065 instructions: globals only it uses are function-scope statics
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 1065-instruction N64 display-list builder: camera packets, a loop over the lights, a `switch` on their number (a jump
table), and an interpreter of packed commands (`c >> 8` the command, `c & 0xFF` the index). Its profile was `-O1 -mips1`
and its saved best a stub (105836); `bnel`, filled delay slots and no `nop` after loads say `-O2 -mips2`.

The source change, and the measured result before and after (scores, the judge used; fast_judge.py, then the app: 0):

- Typed C written from the target: 47434. The nine globals no other function mentions as function-scope `static`: 27827,
  with their types right 14992. On the exact C, `extern` is 54627 and file-scope `static` 54487: a store through any
  pointer (each packet) may alias those, so they are stored and loaded around every packet.
- The called function's own C in front in the same source: 1975 -> 0 on exact C
  (docs/learnings/finding/ido-uopt-static-register-over-call-to-earlier-function.md).

Each of these alone takes the exact C back to the score given (undone one at a time):

- `(*p)->items + i` for an element's address, `(*p)->items[i].m` for its reads: two equal `sll` in two registers. All
  subscripts: 5375 (`cursor_element_pointer_sum`).
- `c = *p >> 8; i = *p & 0xFF; switch (c)`, not `c = *p; i = c & 0xFF; switch (c >> 8)`: 2455
  (`packed_command_fields_read_apart`).
- `if (n != 0) { for (i = n; i != 0; i--) .. }` where the target tests `n` twice (`beqz`): 505
  (`counted_down_loop_own_guard`).
- `a->b = a->c;` for a record copy, not `*q = a->c;` with `q = &a->b`: 482 (`record_copy_named_destination`).
- `x < 1`, not `x < 1.0f`: IDO keeps the comparison's constant in a float register of its own: 365
  (`float_one_compare_integer_literal`).
- A `case` that starts `if (flags & K) { break; }`, not `if (!(flags & K)) { .. }` around its body: 250
  (`case_body_flag_early_break`).
- `if (..) { .. } p++;`, not `p++; if (..) { .. }`: the `addiu` in the slot of the branch that skips the block: 180
  (`step_before_guard_block_after`).
- A loop's steps in the `for` header, not in its last store: 40 (`countdown_store_steps_to_header`).

Failed experiments that would otherwise be repeated:

- A local counter for some of the loops: 7460 and 8570, where the static counter in every loop scored 6508.
- `p++` in both arms of the `if` (825), at the end of the block (695 with an `else`), on the test's line or as
  `p = &p[1]` (180): only the statement after the block is exact.
- The pointer tested by the outer `if` read twice (`if (s->cam != NULL) { cam = s->cam; ..`): 600; assigned before the
  `if` it is 180, then 0 with the step moved.

What is controlled evidence and what is one function:

The scores above are each one edit undone on the exact source, and each named rule brings its case back to 0. The
aliasing reason for the statics is an explanation of those scores, not a trace. One function.
