---
title: an IDO -O1 sound-bank loader, `while (n--)` saves $s0, one counter for every loop, an unread configuration record
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: a 223-instruction N64 loader that stops 16 voices in a loop, creates message queues, rounds a
stream size up, copies the stream bytewise in a countdown loop and reads a table of 16-byte rows. The saved best held 1645.
The target's prologue saves `$s0` (`sw $s0, 0x18($sp)`, `sw $ra, 0x1c($sp)`), which the best never did. Six earlier notes read
that as a value live across calls and looked for a missing local; it is the copy loop's own temporary.

The source change (exact judge, 1645 -> 0, submitted once):

- **`if (n != 0) { do { *d = *s; s++; d++; } while (--n != 0); }` as `while (n--) { *d++ = *s++; }`.** -O1 keeps the
  post-decrement's old value in `$s0` and tests that: `move $s0, $t7; addiu $t3, $t7, -1; beqz $s0; sw $t3` before the loop and
  `move $s0, $t0; ...; bnez $s0` in it. Alone 1645 -> 981; undone on the match, 1250.
- **`i = 0; if (B > 0) { do { f(..); i++; p += 16; } while (i < B); }` as the `for`.** Alone 1165; undone on the match, 571.
- **The counter's start in the first loop's header**, not on its declaration (`sw $zero, 0x3c($sp)` sits after the branch that
  guards the loop). 259 -> 60 once the two loops are right.
- **One counter for all three loops**: the countdown uses the `for` loops' `i`; both have the home `0x3c($sp)`. Two locals: 20.
- **Homes**: locals in descending `spXX` order and no pad. The pad `s32 sp44[2]` in the best stood in for the missing `$s0` save.
- **Two `s16` and a byte set to 10, 0, 0 and never read are one record** (a library's voice configuration, filled and unused).
  Three scalars in descending order: 3, since a `s8` scalar's home ends its word and a record's member starts it.
- The big-endian word sum through byte members (`w->a << 24` + (...)) and the row as an element (`&bank->e[i]`): 150 and 35
  when undone. The library's operand-order families reach the exact bytes from the plain spellings of both too.

Failed experiments that would otherwise be repeated:

- `while (n-- != 0)` and `while (n-- > 0)` score 400: -O1 then computes the test (`sltu $s0, $zero, $t7`) where the bare
  `while (n--)` copies the value.
- `for (; n--; )` scores 30. The two steps as statements after the copy, pointer read first (`s++; d++;`), 4 on one line and 22 on
  three; destination first (`d++; s++;`) on one line is exact.
- On the saved best, before the loops are right: the record alone changes nothing (1645), the counter's start in the header
  alone is worse (1675), and so is dropping the pad (1704, an earlier agent's note).

What the permuter does now: decomp-repair rules `guarded_countdown_postdec_while`, `guarded_do_mid_step_for`,
`unread_narrow_scalars_frame_record` (#4162), `declared_start_to_for_header` and the unread-array site of `search_frame_pad_drop`
(#4167). With the library's operand-order and `ido_sp_declaration_order` families a greedy chain from the saved best goes
1645 -> 981 -> 500 -> 301 -> 107 -> 60 -> 26 -> 11 -> 8. The last step merges the two counters into the one named for its home; the
merge families only offer the other survivor (requested on the repair list).

One function: the scores are this function's. That a bare `while (n--)` copies to `$s0` at -O1 is read from its output, not from
the compiler's source.
