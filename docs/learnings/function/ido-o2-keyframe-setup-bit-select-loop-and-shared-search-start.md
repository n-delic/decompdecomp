---
title: IDO -O2 keyframe set-up is an unrolled bit-select loop, and one local loads the key table in both loops
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An animation's set-up (104 instructions, called through a pointer) in an N64 puzzle game whose default profile is `-O1 -mips1`:
nested loops find each channel's first key and count bytes, a buffer is allocated, and a second pair of loops writes four floats a
channel, each the next packed value or 0.0f by one bit of the key's mask. The saved best was 9233 under the default and 4988 under
the profile above; the target's `beql` and unfilled load slots say `-mips2`.

- Four `andi 1; beqz` tests, each with its own `lwc1`/`swc1` arms and a `sra 1` between them, are one loop IDO unrolled in full:
  `for (k = 0; k < 4; k++) { if (flags & 1) { *dst = *src++; } else { *dst = 0.0f; } dst++; flags >>= 1; }`.
- `sw $zero, -0x20($t2)` after `addiu $t2, 0x24`: `track++; track[-1].a = 0;`, not the stores first.
- `lw $a2, 0xC($a3)` for a pointer read twice in one block, where ours had `$v0` and every later register was one lower: the
  pointer's local is also the one the first loop loads the same field into, `key2 = chan->keys; chan->cur = key2; key = key2;`.
  The copy leaves no instruction. uopt gives a local one register for the whole function, so `key2` competes with the first
  loop's `$v0` and `$v1` as well (that last sentence is a hypothesis: only the score was measured).

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, under the profile above; the app then recorded the match. Typed records written from the target's assembly:

| edit | score |
| --- | --- |
| typed records, `out[k]` in the loop | 3172 |
| `*dst++` in each arm, a cursor beside `out` | 3175 |
| `track++` before the two clears, as `track[-1]` | 2640 |
| `dst++` once after the `if`/`else` | 685 |
| compare operands, owner store before the channel load, cursor before the source load | 485 |
| the byte total cleared after the loads | 425 |
| the first loop's key table loaded through the second loop's local | 0 |

From m2c's draft the library reaches 0 as well, with four new rules (decomp-repair #4414): 12265 ->
`ido_unrolled_bit_select_copy_for` 1093 -> `ido_search_start_in_later_local` 768 -> `m2c_typed_pointer_byte_step` 618 ->
`m2c_spilled_count_second_loop_counter` 99 -> `pointer_local_reuse` and `disjoint_local_merge` 4 -> `unread_stack_scalars_drop` 2 ->
`unused_frame_padding` 0.

Failed experiments that would otherwise be repeated:

At 425, some 40 spellings of the second loop changed nothing or were worse: every order of its five set-up statements, `chan->keys->flags`
without a local, a `do`/`while`, a count down, `dst = chan->out`, `register`, a dead use of the pointer after the loop. The cause was in the
first loop. `while (i--)` for `while (i != 0) { i--;` was 1835. One name for the pointer in both loops, without the copy, was 685 (the same as two).
From the draft, merging the count with the second loop's counter looks best (618 -> 123) and then stays at 22: m2c's `var_t3` and
`var_t3_2` are one register, so they are one local.

What is controlled evidence and what is one function:

One function. The score of each edit is measured; the reason given for the register is not read from the compiler.
