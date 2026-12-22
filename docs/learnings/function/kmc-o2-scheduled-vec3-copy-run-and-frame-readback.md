---
title: a vec3 copy m2c wrote in store order goes back in field order above the scaled read, and a frame vector's sums read it back (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's per-frame racer interpolation step, 122 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`
(the project's profile, unchanged). For each of 8 racers (0x8B4-byte records) that is active, a strided byte table
(`gSlotKindTable`, 7 bytes a row) picks one of two arms. The first copies a vec3 field (0x7FC = 0x23C), fills a frame
`f32 sp10[3]` with that vec3 scaled by `t`, sums it into a position (0x808 = 0x248 + sp10[i]), copies a matrix, scales
the angles into `sp10` for a rotate call, and updates two 4-float arrays in a counted loop. The other arm calls a helper
and updates one array in a counted loop. The saved best (m2c's draft, searched) was 1116.

The source change, and the measured result before and after (scores, the judge used):

Scored with the app's judge (`fast_judge.py`), then submitted (`setup.py try`): 1116 -> 0.
- The else arm's `do { } while` pointer loop as m2c's goto loop (decomp-repair `explicit_loop_backedge`): 1116 -> 466.
  m2c had written the two arms' loops in different forms; the target addresses both through a copy of the record
  pointer (`move $a0, $s1`; `0x790($a0)`), the `do` form was strength-reduced to `$s1 + 0x7dc`.
- The sums read the frame vector back (`F(0x810) = F(0x250) + sp10[2];`, not m2c's temporary): the target reloads
  `0x14($sp)` and `0x18($sp)` after the first sum's store (cse forgets the frame array's words at the store through the
  record pointer, and keeps only `sp10[0]`, read before it). decomp-repair `frame_copy_local_fold`: 466 -> 40.
- The vec3 copy in field order, above the product that reads its first field (m2c had it in sched2's store order,
  0x800, 0x7FC, 0x804, after `t1 = F(0x23C) * t;`): the target loads 0x23C twice, and the copies' values take registers
  in source order. Sorted alone 40 -> 280, moved alone 40 -> 40, both 40 -> 0. decomp-repair rule
  `scheduled_copy_run_restore` (#4244), written for this case.
- A clean rewrite with a record type and index loops reached the same point (650) and needed one more step: the byte
  table declared `u8 gSlotKindTable[][7]` and read `gSlotKindTable[i][0]` (650 -> 0); as `gSlotKindTable[i * 7]` the
  table base is hoisted into `$s3`, a separate `k += 7` counter gave 30 or 320. decomp-repair `linear_subscript_view`
  already makes that step.

Failed experiments that would otherwise be repeated:

`*(i * 7 + gSlotKindTable)` (650, same as `[i * 7]`); the table read through a separate byte-offset counter (`k += 7`
in the `for` header 320, at the loop's end 30). `prove_chain --families all` from the saved best with its default cap of
400 judged variants took `explicit_loop_backedge` (466) and then `call_weight_ladder` (375) and `fence_edge_in` (305),
not `frame_copy_local_fold` (40): with `--max-judged 0` from 466 it found 40 first, so the shorter run's early cut-off
picked a worse branch.

What is controlled evidence and what is one function:

One function. The bisection (each edit alone and together, from the saved best and from the library's 40 state) is
controlled; the readings of why cse keeps `sp10[0]` and not `sp10[1..2]` are hypotheses from the target's loads, not
checked in the compiler's dumps.
