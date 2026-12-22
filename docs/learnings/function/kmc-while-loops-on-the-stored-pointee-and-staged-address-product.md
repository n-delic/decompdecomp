---
title: m2c's guard over a do-while on a stored local is a while loop on the pointee; a constant product in an address sum staged in place (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 94-instruction N64 track-slot walk (an N64 racing game), KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. When the slot
is the main track (or the index is negative), it stores the index and `a + b` to two out-parameters and then subtracts
the track's length while the stored value is at least that length: two loops, one over a `u16` global and a row of a
record table, one over `D[i].f0` and an `s16` element `start[cur][i]` of a record that begins at another global. Otherwise
it recurses on the next slot. The target's signs: in the second loop the bottom test's index load is preceded by
`move $v0, $t0` (a copy of the index register the top of the body reads directly), the symbol addresses are loaded
after the guard, not before it, and the element address is `addu $v0, $a3, $v0` (the hoisted `q + i` first).

The source change, and the measured result before and after (scores, the judge used):

The saved best was an m2c draft with a `__base_` pointer that only the first loop set (2060). A typed rewrite with the
matched neighbours' record view (`typedef struct { s16 cur; u8 pad[0x2C]; s16 start[1][40]; } TrackStarts;`,
`q = t->start[0]`) and m2c's guards and do-whiles kept scored 430. Then, all with the app's exact judge:

1. Guard and do-while (`if (v >= X) { p = &G; do { v = *out - ...; *out = v; } while (v >= X); }`) as the plain loop with
   its setup in the body, `while (v >= X) { p = &G; v = *out - ...; *out = v; }`: 430 -> 160. GCC copies a `while`
   loop's exit test in front of the loop (jump.c `duplicate_loop_exit_test`) with fresh pseudos, which is the bottom
   `move $v0, $t0`; loop.c hoists the setup's addresses after the copied test. The setup left before the `while`: 850.
   Only the second loop matters (the first alone: 430). decomp-repair `guard_setup_do_while_to_while` (#4311).
2. The local dropped: the tests read `*out`, the body is `*out = *out - D[i].f0 + elem;`, and the entry is
   `*out = a + b;`: 160 -> 5. All three parts are needed: with the entry `v = a + b; *out = v;` kept, 145; with
   `v = a + b;` kept and `*out = a + b;` stored (dead `v`), still 145, because cse uses `v`'s pseudo for the stored
   sum. On the repair list (dataflow), request 1797935459-e236.
3. The last row, `addu $v0, $v0, $a3` where the target has `addu $v0, $a3, $v0`: in an address, a product by a constant
   is expanded as a `(mult reg const)` term (expr.c line 5382, EXPAND_SUM), and the address sum comes out as
   `(plus row ptr)` (the `.cse` dump). Assigned to a local in place, `(row = t->cur * 80)`, or staged after the
   subtraction (`v = *out - D[i].f0; row = t->cur * 80; *out = v + *(s16 *) ((u8 *) (q + i) + row);`), it is exact: 5 -> 0.
   decomp-repair `address_product_staged_local` (#4310). A separate `row = t->cur * 80;` statement before the sum
   fixes the operand order but moves the scheduling (105).

Failed experiments that would otherwise be repeated:

- Nine spellings of the element address (`(q + i)[cur * 40]`, `((s16 *) ((u8 *) q + cur * 80))[i]`, `(s32)` casts, the
  product first, `sizeof` forms): all the same instructions (5), or worse.
- Parameter types (`u16`/`s16` for the second argument, `u32` for the index): no change.
- Keeping the do-while and naming the index product in a local shared with the other arm's length (`n`), as the library's
  chain found (`record_offset_view_run`, `arm_private_rename`, `disjoint_local_merge`: 430 -> 120): with the `while`
  form the struct-member reads through that local become loop-invariant and are hoisted (455-700), and the index form
  adds a preheader copy (180).
- The library's chain from the `while` form on `v` reached 30 only by wrapping the recursive call in
  `do { do { ... } while (0); } while (0);` (`local_weight_ladder`) and reading back `v = *out;` (`field_transfer_readback`).
  That is scaffolding: dropping `v` is the real edit.

What is controlled evidence and what is one function:

One function. Each step's score is the app's judge on sources that differ only by that step. The expr.c path is read from
the installed source. The operand order is from the `.cse` dump (insn 170). The duplicated-exit-test explanation is a
hypothesis that fits the target's bottom `move` and the measured `while`/do-while difference.
