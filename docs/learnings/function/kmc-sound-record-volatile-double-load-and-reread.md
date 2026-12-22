---
title: A global loaded twice is volatile, a short-circuit operand reads the stored member back, a one-bit flag is s8 (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: short_circuit_operand_stored_field_reread, double_load_extern_volatile_read_order, sum_local_before_inner_if, bit_flag_local_s8, halfword_index_word_read_u16, callee_parameter_width
---

What the function (or case) looked like and the exact compiler and flags:

A 93-instruction N64 sound-record updater, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's profile,
unchanged). It takes a record and an `s16` flag; when the flag is set it bumps the record's count, stamps it with
the game timer, moves an object by a racer's velocity scaled by the elapsed time, and sets an animation frame from a
`u16` table; otherwise it releases the record. The target loads the timer twice in a row (`lui $at, %hi(G); lwc1
$fv1, %lo(G)($at); lui $at, %hi(G); lwc1 $fv0, %lo(G)($at)`), tests `!loop || count < 6` with branches
(`addu $v0, $a2, $zero; beqz $v0; slti $v0, $v1, 6; beqz $v0`), computes `flags + count` in a `beq`'s delay slot,
and reads the table with `lhu` at its own symbol.

The source change, and the measured result before and after (scores, the judge used):

Saved m2c best 1989. Scores from `fast_judge.py` (the app's judge); the final source judged 0 in the app.
1. Typed records for the parameter, the racer table and the object table, `releaseSoundRecord(rec, 1)` (the missing
   argument `signatures.py` named): 1989 -> 1560.
2. The callee called through an unprototyped declaration with `(s16)rec->slot`, so the `u16` element is passed
   zero-extended (`lhu`): 1560 -> 1360 (`callee_parameter_width` finds it).
3. `if (count < 16 && (!loop || count < 6))` after `rec->count = count;` as `... || rec->count < 6`: 1360 -> 900.
   fold-const.c's fold_truthop makes `a || b` of two comparisons branch-free (`sltiu`, `slti`, `or`) when the right
   comparison's operands are simple locals; a member read is not simple, and cse still reuses the stored register.
4. `extern volatile f32 gGameTime;` with the subtract (`dt = (gGameTime - prev) * 0.125f;`) written before
   `rec->time = gGameTime;`: 900 -> 480; volatile alone 880, the order alone 900. cse.c never merges a scalar
   global's two reads across record stores (note_mem_written only invalidates it for a non-struct, non-sum store),
   so only volatile gives two loads; two volatile reads keep source order, and sched.c's true_dependence still lifts
   both scalar loads above the record stores. The same game's timer is volatile in
   `branch_slot_load_extern_volatile`'s case too.
5. `s32 idx = flags + count;` set before the inner `if (mode != 5)` and read in the call: 480 -> 105.
6. `s8 loop` for the one-bit flag: 105 -> 0 (alone 480 -> 380). The test of the narrow value copies the
   register the `andi` wrote.

decomp-repair #4304 (`short_circuit_operand_stored_field_reread`, `double_load_extern_volatile_read_order`,
`sum_local_before_inner_if`, `bit_flag_local_s8`) chains steps 3-6 from 1360 to 0 in typed C and from 1364 to 4 in
m2c's spelling; #4305 adds `halfword_index_word_read_u16` (m2c's `(s16) *((s32 *)((s8 *)T + idx))` is an `lh`
of `T + 2`; 459 -> 109). The rest (m2c's stale `var_a2 = arg2;` parameter copies, and the object table's extern
typed by its 0x38 stride, without which two stale address sums take unread frame slots: 0x28 against 0x18) is
repair request 1797934415-fff9.

Failed experiments that would otherwise be repeated:

- The timer as a one-member record (`gGameTime.t`): cse reloads it after the record stores, but sched keeps the
  reload below them (both in-struct), 1505-1965.
- The timer volatile with the store's read written first: the reload sits after the store, 1340.
- Respelling the `||` operands (`!x`, `x == 0`, `!(flags & 0x10000)`, the bit tests inline): all compile to the same
  `sltiu`/`or` (grid.py's invariant hint), 2485 with the inline forms.
- `u8`, `u16`, `u32` for the flag: only `s8` gives the copy; `u8` for the mode changes nothing.
- A cast to a row type at the use (`((Row *)G)[i].w[0]`, `(s32 (*)[14])G`) leaves the 0x28 frame; only the
  extern's declared type removes the stale slots.

What is controlled evidence and what is one function:

One function. Each step's score alone and together was measured from the state before it; the compiler reasons are
hypotheses read from the GCC 2.7.2 source (cse.c note_mem_written/invalidate_memory, sched.c true_dependence,
fold-const.c fold_truthop), not traced in dumps, except the frame slots (greg dump: pseudos 114 and 125 with no
class).
