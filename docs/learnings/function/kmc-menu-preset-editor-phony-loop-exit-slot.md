---
title: A phony do/while(0) around a goto loop makes reorg predict its exit not taken (KMC GCC 2.7.2), and a byte record's block move needs word alignment
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 menu handler, 451 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. It copies a 0x230-byte spawn list
from a global into its frame (GCC's 16-byte word block-move loop, no alignment test), spawns it, then either commits the
player's six-entry preset (a five-step flag scan, a dirty flag set when `compareBytes` differs) or edits it: up/down
move a per-player cursor, a button pair resets the preset, left/right step the entry under the cursor with a
"sound played" flag, and the edit repeats while the entry is one the cursor may not rest on (`retry:` ...
`if (v == 9 || ...) goto retry;`). A 5x6 duplicate check marks both entries of each equal pair. The m2c-derived saved
best was 11418; one branch reads an uninitialised `u8` that shares `$s1` with the preset pointer (`andi $a1, $s1, 0xFF`).

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, then `compile_and_diff` (matched best 0). Each row is one edit on the previous one.

- Typed rewrite from the target (records for the 0x30-byte input rows, `s8 gDefaultPresets[][6]`,
  `u8 D_80141574[][6]`, `u8 gTextWindowPresets[][1500]`), the copy as `specs = D;` of a `{ u8 data[0x230]; }` record,
  the edit as a `do`/`while`: 11418 -> 6088.
- The edit as a goto loop (`retry:` ... `goto retry;`): loop.c merged the five `la D_800F8254` movables of the
  do/while into one (savings 3) and hoisted it into `$s0`; with no loop it keeps the target's `lh %lo(D)($v1)` form and
  the 0x270 frame: 6088 -> 4850 (library: `explicit_loop_backedge`).
- The copied record with word members (`s32 data[0x8C]`, or a union with an `s32`): a byte record has alignment 1, so
  GCC's block move gets `or; andi 3; beqz` and an `lwl`/`lwr` arm before the same loop: 4850 -> 2125 (new rule
  `byte_record_word_aligned`, decomp-repair #4774).
- The pair of flag stores as one chain, `row[i] = row[j] = 1;`: the row address is computed once and `[j]` is stored
  first, as the target does: 2125 -> 470 (`constant_store_chain`).
- The sound flag `s8` (or `s16`), not `s32` or `u8`: its test becomes `move $v0, $a2; bnez $v0` as in the target (`u8`
  gives `andi 0xff`, `s32` tests `$a2` directly with a `beql`): 470 -> 70 (`flag_web_narrow`).
- `do { played = 0; retry: ... if (..) goto retry; } while (0);`: 70 -> 0 (`phony_loop_weight`). The one row left was a
  delay slot: the exit branch `bnez $v0, L` (L: `move $t1, $zero`, `dup = 0`) had `move $t1, $zero` stolen from its
  target where the target fills it from the fall-through (`addiu $v0, $a1, -0xa`).

The rule (reorg.c and loop.c of the 2.7.2 source in the toolchains folder): `mostly_true_jump` returns -1 ("a branch
outside a loop is highly unlikely") when the jump's label has `LABEL_OUTSIDE_LOOP_P`, before it looks at the condition
(`NE` alone predicts taken, so reorg steals from the target). loop.c's `find_and_verify_loops` sets that bit through
`mark_loop_jump` for every jump that leaves a loop, before `scan_loop` decides a loop is phony (first insn after
`NOTE_INSN_LOOP_BEG` not a `CODE_LABEL`) and skips it. So a phony `do { } while (0)` around the goto loop gives its
exits the "unlikely" prediction (slot filled from the fall-through) while nothing is hoisted. A plain goto loop has no
notes (predicted by its `NE`), and every real loop form hoists the address again.

Failed experiments that would otherwise be repeated:

- `do`/`while`, `for (;;) { if (!c) break; }`, `while (1) { if (c) continue; break; }`: all 1583, the address hoisted.
- `do { retry: ... } while (0);` (the label first): not phony, loop.c hoists again (1583).
- `do { played = 0; } while (0);` alone before the label: 70 (the fence must hold the exit branch).
- `u16` flag: 470, like `u8`.

What is controlled evidence and what is one function:

One function, matched in the app. The reorg/loop.c mechanism is read from the compiler source and agrees with the
dumps (`passes.py --save`: the do/while's `.loop` shows the merged movable "moved"; the phony form leaves the notes).
The library reached 0 by itself from the 2125 state (`prove_chain.py` with `constant_store_chain`,
`flag_web_narrow`, `phony_loop_weight`). The step from m2c's staged-word copy loop to a record assignment is still
missing (`block_move_struct_assign` declines it); requests 1797893676-a2d0 and 1797950373-1df4 on the repair list
cover it.
