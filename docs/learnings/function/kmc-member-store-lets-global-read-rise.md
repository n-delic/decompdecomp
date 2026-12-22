---
title: A record-member store lets a later global read rise above it, and a loop that skips an out-of-range index (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
families: offset_store_one_member_record, flat_table_row_subscript, loop_tail_step_into_for, loop_counter_chain, cursor_lockstep_fold
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racer input update of 219 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. A loop over four
controllers copies and ORs halfword button words, with an inner loop over 16 bits that counts how long each button is
held in a `u8 [4][16]` table; then a loop over the players' 0x30-byte input records stores two halfwords picked by the
record's controller byte (`p->held = (c != 5) ? T[c] : 0;`) and calls two updaters unless two global flags are set.
The saved best scored 4966.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (`fast_judge.py`, equal to the app's score), each step on the previous one:

| edit | score |
| --- | --- |
| saved best | 4966 |
| rewritten from the target: inner loop as `for (j = 0; j < 16; j++) { if (j == 0x1000) continue; ... }`, one record pointer for the second loop, no `if (playerCount > 0)` around it | 2000 |
| counter table `extern u8 T[][16]`, read `T[i][j]` (the target computes `T + i * 16` once per outer pass) | 1350 |
| one `u16` counter for both loops (the target keeps both in `$s3`) | 1175 |
| record pointer stepped in the `for` header, `i++, p += 0x30` (the target steps the counter first) | 805 |
| the second halfword store as a record member | 0 |

The last step is a scheduling fact, not layout: `*(u16 *)(p + 6) = v;` and `((struct { u16 f; } *)(p + 6))->f = v;`
store to the same address, but only the second is a structure reference (`MEM_IN_STRUCT_P`). GCC 2.x's alias test lets
a varying-address structure store pass a fixed-address scalar read, so the scheduler lifts the following
`lb %lo(G)` above the store and the store lands in the `bnez`'s delay slot; with the raw store the load stays below it,
the conditional value's store is duplicated into both arms and every later row shifts. Only the store just before the
global's read matters (the first store alone as a member: still 805). A named record type
(`typedef struct { u8 racer; u8 controller; u16 held; u16 unk4; u16 pressed; u8 pad8[0x28]; } PlayerInput;`) gives the
same 0; the extern's type, the pointer's type and the byte reads make no difference.

The inner loop's `if (j == 0x1000) continue;` is the target's `beql $v1, $t7(0x1000), Linc; addiu $t0, 1`: a bit
index compared with the controller's START mask, a bug in the game that never fires. `break` there scores 210: it is
`continue`.

From the clean rewrite the library alone reaches 805 (`flat_table_row_subscript`, `loop_tail_step_into_for`,
`loop_counter_chain`), and the new rule `offset_store_one_member_record` (decomp-repair #4558) closes 805 -> 0 in one
step. From the saved best two steps are missing, both on the repair list: `cursor_lockstep_fold` does not fold a
follower cursor read through `*(T *)(q - 4)` casts and seeded `SYM + 6` (the saved best's `s0`, which is loop.c's
own giv; 4966 -> 3640, with the loop's entry guard dropped 3440), and the saved best's rotated
`while (j != 0x1000) { ...; j++; if (j >= 16) break; }` has no rewrite to the `for` with `continue` (4966 -> 4051; a
rule cannot check that 0x1000 is out of the loop's range). With both by hand (2535) the library finishes:
`linear_subscript_view` 1400, `offset_store_one_member_record` 555, `loop_tail_step_into_for` 195,
`loop_counter_chain` 40, `assignment_at_use` 0.

Failed experiments that would otherwise be repeated:

- A `u16 v` local for both conditional values, stored after each `if`/`else` (1380 from 1350; with the store as a raw
  cast it compiles the same as `?:`: 805 either way at the last step).
- Separate counters for the two loops (1350; one counter 1175).
- prove_chain `--families all` from the saved best wanders (4221, 3716, 3066 at the 400 cap); from 805 none of 765
  children improves without the new rule.

What is controlled evidence and what is one function:

The member-store step is verified on this function (each of the four store spellings judged; the rule's three
children judged 0, 805 and 0). That the effect comes from `MEM_IN_STRUCT_P` in GCC 2.x's alias test is the reading of
the scheduler's behaviour consistent with `global_array_member_read` (the read-side sibling) and
`member_store_plain_deref` (the opposite rewrite); it was not traced in `-dS` dumps here.
