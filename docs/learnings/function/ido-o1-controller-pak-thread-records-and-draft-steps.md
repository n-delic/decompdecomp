---
title: an IDO -O1 controller, pak and Game Boy pak thread (1780 instructions), exact from typed message records in three compiles and from its saved best by library steps alone
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: an N64 thread that waits for a message in an endless loop and polls five more queues
(rumble, EEPROM, controller query, controller pak, Game Boy pak), with two jump tables. Eight claims released it unread as
too large; the saved best was 17538, a wrong program in places: m2c's `p + 0x10` on a halfword pointer adds 0x20, and
byte fills went to a stand-in `u8 sp[256]` while the calls read `s32 sp38[8]`.

**By hand.** One typed rewrite from the target: a record for the thread's state (its queues, the per-channel pak records
of 0x68 bytes as an array member) and one for each message, one local per named frame slot in descending `spXX` order.

| edit | score |
|---|---|
| the rewrite, first compile: every instruction right but registers and slots | 2304 |
| an unused word declared between the locals at 0x84 and 0x7C (two more at 0x70 and 0x6C were there already) | 1275 |
| `if (count > length)` for `if (length < count)`, `count` a `u8` global just stepped | 0 |

- One comparison's operand order moved every `$t0`/`$t2` for the 1,500 instructions after it. When all rows are two
  registers exchanged from one place on, look at the last statement before the first row, not at the rows.
- `case` order in a small `switch` is the arms' order in the target; the compares are in the cases' numeric order.
- The unused words are frame homes of locals nothing reads; the match relies on their declarations.

**By library steps**, from the saved best (17538), each scored on top of the ones above:

| step | score |
|---|---|
| `m2c_frame_word_buffer_byte_fills`: the fills as `for` loops on one `u8 sp38[0x20]` | 16293 |
| `m2c_pointer_constant_sum_bytes`: `(u8 *) p + 0x10` | 14693 |
| `m2c_error_exit_goto_loops_for`, `guarded_do_step_copy_for`: `for` loops with a `break` | 13105 |
| `nested_ne_four_case_switch` | 11356 |
| `record_reads_above_flag_stores` | 10747 |
| `goto_message_loop_switch`: `while (1) { ..; switch (*msg) { .. } }` | 9423 |
| `stored_shift_byte_compared`, `stored_byte_copy_byte_read` | 8950 |
| `tested_element_address_subscript` (8995), `tested_call_argument_frame_local` | 7512 |
| `frame_slot_web_local_joined`, `nested_frame_local_hoist`, `shift_add_product_times_six` | 6530 |
| `byte_row_product_subscript_base_first`, now with a record member as the index | 5936 |
| `switch_cast_subject_unsigned_view`, now with m2c's field form | 5081 |
| `remainder_test_implicit_nonzero`, `stored_read_reread_at_tests`, `m2c_unread_scalars_drop_all` | 2513 |
| `relational_operand_mirror` | 1119 |
| `ido_sp_frame_gaps` | 0 |

Seven of the new steps are worse alone on the saved best (the loops with a failed-call exit 17768, the reads 17960, the element
18501, the joined slot 17818), so a search that keeps only improving children cannot take them: always taking the best improving child
of the same rules stops at 6539. Rewrite the draft's loops, switches and locals first, whatever the score does, and turn operands
round last. Before these rules
no shipped rule had an improving child there. The write loop's `goto`s and the bank test's shared label needed no change:
IDO -O1 makes the same code from them.

New and widened rules: RetroReversing/decomp-repair#4621. One function; the scores are measured, the compiler's reasons
are read from its output.
