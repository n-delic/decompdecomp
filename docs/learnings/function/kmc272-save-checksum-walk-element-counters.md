---
title: KMC 2.7.2 save-checksum walk: byte-offset counters and a stepped record cursor as element counters, the retry as a goto
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: offset_counter_cursor_element, stepped_offsets_index_counter, counter_slot_pointer, single_use_inline, mask_to_narrow_cast, loop_goto_form, do_exit_into_loop, callee_arity_trim, arm_private_rename
---

What the function (or case) looked like and the exact compiler and flags:

A 232-instruction N64 save-slot writer (gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2), saved best 3488 after 42 attempts by six
agents: it checksums five 0x5DC-byte records of a 0x2300-byte slot in sub-ranges (nested loops of 6-, 0x18- and 8-byte pieces),
writes the slot to the controller pak through a retry loop, and on an error runs a menu loop until the player answers. The
target's tells:
- each inner loop starts with a copy of the record pointer into a fresh saved register (`move $s5, $s4` before
  `addiu $s2, $zero, 0x3C; addiu $s3, $zero, 0x1E`; `move $s2, $s4` between `move $s0, $zero` and `addiu $s1, $zero, 0x534`),
  while the plain calls between the loops use `$s4` itself: the record's address is an invariant loop.c hoisted out of each
  inner loop, so the source has no pointer local, only the element written at each use;
- the slot's address (`arg0 * 0x2300`) and `arg0 * 0x68` are computed again after `jal pakMutexLock` on every retry: the retry
  is a label and a backward `goto` (no loop notes, so nothing is hoisted out of it);
- `addiu $s3, $zero, 6`, `sll $s1, $s0, 16`, `addiu $s4, $zero, 0xFF` and `addiu $s2, $zero, 1` sit before the menu loop although
  only the code after it uses them: that code is inside the loop, on its exit (`for (;;) { ...; if (f() & 0xFF) { TAIL; break; } }`);
- `addiu; andi 0xff; sltiu 2` on the status: `(u8)(r - 1) < 2`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (fast_judge, then compile_and_diff 0). Written from the target: a typed slot (`u8 hdr[0x590]; Rec recs[5];`) and
record (`e1E[5][6]`, `e3C[5][8][0x18]`, `e534[21][8]`, ...), every address as `SLOTS[arg0].recs[k].e3C[j][i]`, `for` loops over
element counters, `retry:` with `goto retry`, the menu tail inside its loop: 0 at the first compile of that version (the earlier
versions on the way: no `blk`, still a `p` local 2501; record-indexed 770; goto retry 275).

Reverting one edit of the match at a time: the retry as `for (;;)` 495, the menu tail after a `do`/`while` 1320, the saved best's
`(u32)((r - 1) & 0xFF) >= 2U` test 225, a `blk` local for the slot 1291. The library finds the first three back to 0
(`loop_goto_form`, `do_exit_into_loop`, `mask_to_narrow_cast`), not the last (`single_use_inline` refuses `&` in the expression).

From the saved best's own spelling the loop region needs, together (each alone worse, 923 -> 1118 for the first):
`offset_counter_cursor_element` (the byte counter `k += 0x5DC` beside `p += 0x5DC` as `k < (0x1D4C + 0x5DC - 1) / 0x5DC; k++`
with `p = BASE + k * 0x5DC` at the top), `counter_slot_pointer` (the 0x18 and 0x534 loops), `stepped_offsets_index_counter`
(`for (a = 0x3C, b = 0x1E; a < 0x3FC; a += 0xC0, b += 6)` as `a_index` with the bound `0x3C + a_index * 0xC0 < 0x3FC`), and
`p` inlined at all nine uses; then the retry as a goto, `do_exit_into_loop`, `callee_arity_trim` and `arm_private_rename` (the
best's dead `i = D_8013482E * 3;`) reach 0. The two new steps are decomp-repair #4423's rules; the retry loop with its
`continue` and the nine-use inline are on the repair list (loop_goto_form refuses a `continue`; single_use_inline's limit of 8
cuts the all-uses child).

Failed experiments that would otherwise be repeated:

- An element counter bounded by the count, `for (a_index = 0; a_index < 5; a_index++)`, with `a`/`b` set from it: 1011 where the
  offset bound `0x3C + a_index * 0xC0 < 0x3FC` is 0 (biv elimination compares the offset's giv, `slti $v0, $s2, 0x3FC`).
- The outer loop the other way round: the bound written as the offset (`k * 0x5DC < 0x1D4C`) is 1611 where the count (`k < 5`)
  is 0.
- The record's address as a pointer local set at the top of each pass (`p = BASE + k * 0x5DC;`): 923, the copies before the
  inner loops come out only with the address written at each use.
- A byte-offset outer counter (`k += 0x5DC`, address `... + 0x590 + k`): 2201, against 515 for the element counter.

What is controlled evidence and what is one function:

One function. The reverted-edit scores and the step chain are controlled (one edit at a time on the exact source, the app's
judge); why loop.c makes the copies is a reading of the target, not checked in loop.c's source.
