---
title: IDO -O2, one stack buffer filled a byte at a time and then four at a time is two index loops, and a timer call's lone $a3 constant is a u64
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

libultra's Game Boy pak initialisation in an N64 game, 134 instructions. The project's profile was `-O1 -mips1`, where the
saved best stood at 7373 with a stray `return` before the tail (a wrong program). The closest attempt kept under another
profile was 3226 under `-O3 -mips2`; it scores the same 3226 under `-O2 -mips2`.

**Symptom:** `addiu $a0, $sp, 0x50; addiu $v0, $sp, 0x30`, then a loop `addiu $v0, $v0, 1; sltu; bnez; sb -1($v0)`; later a
second fill of the same bytes with four `sb` a pass and `bne` on `$sp + 0x50`. Before the timer call `lui $a3; ori $a3`,
`addiu $a2, $zero, 0`, two zeros at `0x10`/`0x14($sp)` and nothing in `$a1`. At the end `lw $t4` (a saved parameter), `addiu $t5`
(a constant), `lw $t6` (another parameter), with the stores in another order.

**Reading:** both fills are `for (i = 0; i < 32; i++) { temp[i] = K; }` with one `i`. IDO makes the cursor and the end
pointer and unrolls only the second. The timer takes two `u64`s: an o32 `u64` skips `$a1`. m2c's draft drops the constant
altogether. IDO numbers the temporaries in source order and as1 moves the stores afterwards, so the listing's store order
is not the source's; the `$tN` numbers are.

**What matched:** the SDK's shape on typed records, with `s32 i; s32 ret; u8 temp[32];` in that order. It scored 785 on
plain `i < 32` loops; the order of the seven stores at the end (parameter, constant, parameter, then the rest) gave 0.

**The same as edits, under `-O2 -mips2` (the isolated judge):**

| step, from the kept attempt | alone | in a chain |
|---|---|---|
| start | 3226 | 3226 |
| both fills as index loops, `i` first, buffer last (`byte_buffer_fill_cursors_to_index`) | 1550 | 1550 |
| the timer's `u64` parameters (`timer_wide_arguments`) | 2441 | 730 |
| the parameters' stores first (`saved_argument_store_first`) | 2496 | 0 |

| step, from m2c's draft | chain |
|---|---|
| start | 7171 |
| `timer_wide_arguments` (the constant read from the target's `lui $a3`) | 5736 |
| `saved_argument_store_first` | 5026 |
| `sp30`, `sp50` and `sp4F` as one buffer (`m2c_frame_bytes_two_fills_buffer`) | 731 |
| one status local for every call (`m2c_call_result_code_local`) | 555 |
| `field_width`, which the library had (`u8` stores of 0x84 and 0xFF) | 0 |

The other five are decomp-repair rules (its PR #4374).

**Did not help:** only the first fill as an index loop (4777, worse than none); `i < sizeof(temp)`, an unsigned compare
(1645 where `i < 32` is 785); a pointer `for` for the first fill (1345); the loop's body on a line of its own (as1 orders
the four unrolled stores -3, -2, -1, -4: 40 instead of 0); the buffer declared first (11 instead of 0); `-mips1` (2180
where the same C is 1645 under `-mips2`). `disjoint_local_merge` merges one of m2c's status locals and stalls at 18, since
the frame is right only when all of them go.
