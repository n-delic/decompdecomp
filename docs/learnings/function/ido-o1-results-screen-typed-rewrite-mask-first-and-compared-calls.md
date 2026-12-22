---
title: IDO -O1 results screen from typed records: mask-first bit clears, a tested post-decrement and two compared calls
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 1614-instruction N64 results screen that also scans a controller pak for a free note, IDO 5.3 `-O1 -mips1 -G 0
-non_shared -Xcpluscomm -Wab,-r4300_mul`. The saved best was 18367: an `if`/`else if` ladder on a state byte, a `goto` loop
with an exit label inside its last test, some twenty `temp_*` locals, and scalars for a 0x20-byte pak note record.

The source change, and the measured result before and after (scores, the judge used):

Written once from the target with records (game state, 0xD8-byte players, the pak note), locals declared in descending
`spXX` order (inner ones in the block that uses them), a `switch`, `for` loops and `x += width(..);` before each draw:
3208 at the first compile (fast_judge), 695 after three edits, 0 once the loop headers took both steps; the app recorded 0. The shapes that mattered, each put
back alone into the matching source:

- `G = ~(1 << n) & G;`, not `G &= ~(1 << n);`: 2255. The target's `and $t9, $t2, $t1` has the `not`'s register first. The
  test beside it is the other way round, `if (G & (1 << n))`: 1310 for the exchange.
- `if (G-- == 0)`, not `G -= 1; if (G == 0)`: 4605. `sltiu $s0, $t0, 1; addiu $t1, $t0, -1` both read the loaded register.
- `p[i].name` or `(u8 *) p + i * 0xD8`, not `&p[i]` (1035: the index is loaded first) nor `(i * 27) << 3` (2790: the
  product and the shift get a temporary each). In the loops the same target wants `&p[i]`.
- `if (f(a) != f(b)) { }` for two calls whose results are never used: 492 without it. The only trace is `andi $s1, $v0,
  0xFF` in the second call's slot, and `$s1` saved; `f(a) != f(b);` and `f(a) + f(b);` as statements keep nothing.
- `for (..; i++, y += 25)`: 720 with the steps exchanged, 367 with one of them at the end of the body.
- `y += 13; x = 58;`: 436 with the two exchanged. `p = &e[i];` before the display-list packet, not inside its cursor step: 840.

From the saved best itself the same bytes were reached step by step (0), which is where decomp-repair #4640's rules come
from: `stepped_local_copy_call_compound`, `goto_loop_two_labels_for`, `and_not_bit_mask_first`,
`scaled_product_shift_constant`, `discarded_call_pair_compare`, `tested_word_field_temp_inline`,
`loaded_record_pointer_call_fields_inline`, `packet_cursor_unrelated_statement_first`, `nested_arm_triple_tail_sink`,
`literal_set_after_neighbour_step`, and two sites each for `guarded_do_step_copy_for` and `global_postdec_old_value_test`.
Eleven of them in a row take 18367 to 11322.

Failed experiments that would otherwise be repeated:

- A `u8 pad[22]` for the hole above a halfword home changes nothing (232, as without it): IDO word-aligns an array's
  home. `s32 pad[5]; s16 pad2;` or the real record gives 0.
- Most single steps from the saved best leave the score level or worse (a `for` for the `goto` loop: 17393 -> 17393; one
  temporary dropped: 16020 -> 16489); don't judge them one at a time.

What is controlled evidence and what is one function:

The numbers above are controlled (one shape changed in the matching source). That the empty comparison was in the
original, rather than another use of both results that IDO drops, is a hypothesis: `==` gives the same bytes.
