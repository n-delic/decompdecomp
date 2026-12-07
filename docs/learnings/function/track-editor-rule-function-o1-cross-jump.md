---
title: A 9511-instruction track-editor rule function under -O1: flag updates after the trailing guard keep the arms' fixes uncrossjumped
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
evidence: verified
date: 2026-12-02
---

What the function looked like and the exact compiler and flags: an N64 racing game's track-editor rule function, 9511
instructions, one prologue and one `jr $ra` (not a boundary problem), 150 calls, no jump table. It reads a selected
cell's line height (0, 0x3C, 0x78) and the motion direction, then a long `else if` chain on the glyph code's ranges
(`code < 5`, `(u8)(code - 5) < 5`, `(u8)(code - 0xA) < 3`, ..., `(s8)code == 0x2A..0x2D`), each arm either calling two
matched sibling rules (`if (rule(sel, nA, gA)) changed |= 1;`) or writing the neighbour cell itself in one of three
sub-arms (`if (n != info->unk2 && line(sel) == line(n)) { line(n) = 0x78; code(n) = T[g]; if (info->unk0 == 4)
code(n) += 0x2E; changed |= 2; }`), then height updates for two goal cells and a refresh of the changed cells. Its old
saved best (m2c at -O2) was 775975; the neighbours in its file are `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1`, and
the match applied that profile to this function only (a `compiler_experiments` trial, then `suggest`).

The source change, and the measured result before and after (fast_judge under -O1, then the app's trial):
- m2c's draft of the target (`-t mips-gcc-c`, with the matched siblings' record types as context) with its types fixed:
  270175. Written as plain C without m2c's gotos (every arm written out, the compiler cross-jumps the identical
  tails itself): 79480. The frame (0x58, with 0x20 bytes no instruction uses) came right by itself.
- `changed |= bit;` written after the trailing `if (info->unk0 == 4) code(n) += 0x2E;` of each sub-arm instead of
  before it, at all 144 sites: 79480 -> 2120. With the update first, jump.c's cross-jumping (`find_cross_jump`
  walking back from each arm's `goto END`) folds the identical guarded fixes of every arm into one copy (the build had
  25 `addiu $v0, $v0, 0x2E`; the target has 63). With the update after the guard, the guard's join label sits between
  the fix and the update; the walk stops at a label in the jumping block, so every arm keeps its fix, and reorg fills
  the guard branch's delay slot with the update (`bne $v1, $v0, END; ori $s0, $s0, 2`). One site at a time scored
  79000..171865: only all sites together pay. decomp-repair `update_after_guard_all` (guard_tail_repairs).
- Two flags (`s32 s4, s5`, only ever 0 or 1, tested in `if (s5 || s4)`) reused for the two goal-cell locals the block
  after them reads (`pA = D_801C7AD8[...]` -> `s5 = ...`) and declared `u8`: 2120 -> 505. The target keeps those cells
  in `$s5`/`$s4`, and `sltu; sltu; or` for the flag test needs the narrow type (`s5 || s4` on `s32` gave `sltu; or`).
  Either half alone was worse (narrowing 2725, reuse 4400). decomp-repair `dead_flag_local_reuse` (guard_tail_repairs);
  the existing `dead_scratch_reuse` stopped at 1645.
- The second goal cell's index `D_801C7066` declared as a one-member record (`extern struct { u16 cell; } D_801C7066;`):
  505 -> 0. Read twice in one extended block with a store between, the record's address is built once
  (`lui $t0; addiu $t0, %lo(D_801C7066)`, `lhu $v0, 0($t0)` twice); the plain scalar is reloaded with `lui; lhu %lo`.
  The same shape is how `D_801C6BB0.x`/`.y` (a two-byte record) are read in the function.

Failed experiments that would otherwise be repeated: swapping the flags' declaration order (no change: allocation is by
priority); `changed |= bit;` moved to the top of each sub-arm (185145); the fix as `do { } while (0)` or as
`code = code + 0x2E` (no change); tuning the old -O2 saved best.

What is controlled evidence and what is one function: one function, judged exact by the app (`matched`, best 0). The
three library families reproduce each step from the state before it on this function's own source (79480 -> 2120,
2120 -> 505). The cross-jump rule (a label before the jump stops `find_cross_jump`) is GCC 2.7.2 jump.c, read in the
installed source.
