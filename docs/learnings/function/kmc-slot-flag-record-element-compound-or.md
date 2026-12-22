---
title: A slot table's flag word or-ed through the declared record element, as one compound assignment (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

A 188-instruction N64 leaf sets a slot table entry's flag bits, bumps a vertex counter and its high-water mark, then
writes eight fixed-point corners of a box. The target reads the entry as `lui $v1, %hi(T); addu $v1, $v1, $a0;
lw $v1, %lo(T)($v1)`, then `or` with `0x380000` first and with `idx << 22` second, and stores it back with
`lui $at; addu $at, $at, $a0; sw $v1, %lo(T)($at)`. The saved best (2390) wrote the update through byte arithmetic,
`*(u32 *) (T + i * 0x38) = *(u32 *) (T + i * 0x38) | 0x380000 | (idx << 22);`, and got `addiu %lo(T)` folded into one
address register instead, with the store moved ahead of the counter update.

Two edits, measured with the app's judge (`fast_judge.py`, then `compile_and_diff`, which recorded the match):
- the table as the game's record array (`extern struct Ent T[];`, the 0x38-byte record other matched functions in the
  game already declare) and the word as its first member: `T[i].a = T[i].a | 0x380000 | (idx << 22);`: 2390 -> 1885;
  the `%lo` folds into the load and the store, the `or`s still come in the wrong order;
- the same statement as a compound assignment, `T[i].a |= 0x380000 | (idx << 22);`: 1885 -> 0. The compound groups
  the constant and the shifted index first, which gives the target's `or` order.

Failed experiments that would otherwise be repeated: the compound assignment on the byte-arithmetic form
(`*(u32 *) (T + i * 0x38) |= ...`) is worse, 3325; only the record element first, then the compound, closes it.
`prove_chain.py --families all` from the saved best takes `const_mul_shift_factor` first (1630, `(i * 7) << 3` in one of
the two address copies), after which the two copies no longer read alike, no record family fires, and the chain stops
at 1250. Naming `record_slot_rows` (or `table_record_subscripts`) and the compound step gives 2390 -> 1885 -> 0.

What is controlled evidence and what is one function: one function. The library had the record step
(`record_slot_rows`, `table_record_subscripts`); the compound step was missing for member places and bitwise chains
and is now a second site of the JSON rule `self_assign_to_compound` (decomp-repair #4330), which takes
`L = L | A | B;` (one of `|`, `&`, `^`, the same place on both sides) to `L |= A | B;`.
