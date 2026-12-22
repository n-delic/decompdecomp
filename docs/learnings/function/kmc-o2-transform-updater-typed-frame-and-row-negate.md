---
title: KMC GCC transform updater, typed from the target: 8-aligned frame arrays, a two-case switch, a pool double literal and a row-negate loop through one pointer
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

A 232-instruction N64 object updater, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`: on message 0 it advances a
bounded value, fills a 9-float transform (angles, position, scale) through a call, and then either builds a look-at
matrix (a constant up vector copied from a global, two elements replaced by `-sinf`/`cosineF` of an angle), negates
two rows of it and installs it, or writes a rotation matrix scaled by the transform into a table entry, comparing
each scale with `1.0`; on message 3 it clears a word and masks a halfword. Frame 0xA8.

Judged with the app's judge (standalone judge-worker, then compile_and_diff for the match):

- m2c's draft, autopilot's best: 7260 (frame 0x98).
- Written from the target: `switch (msg)` with case 0 first, records for the object, its info and the two global
  tables (`gEntryPool[i].index`, `gObjectEntries[k].mtx`), the transform and a `f32 mtx[12]` declared in the block
  that calls the transform's filler, the three vectors in the arm that uses them, the up vector a record copy of the
  global, the scale tests `!= D_800D2498` (`extern f64`): 1925.
- The tests written `!= 1.0` (the target loads the pool double once with `ldc1` and keeps it across the three tests;
  an `extern` is loaded again after each run of stores through the entry pointer): 860. decomp-repair
  `double_literal_global` does this step (1925 -> 860 in prove_chain).
- The row negation `mtx[i] = -mtx[i]; mtx[i + 6] = -mtx[i + 6];` written on a `f32 mtx[4][3]` as `mtx[0][i]`,
  `mtx[2][i]`: 0. The target walks one pointer, `lwc1 0x28($v1); lwc1 0x40($v1)`, both loads before the stores; the
  flat form gives two pointers and load/store pairs. `mtx[6 + i]` and a `do`/`while` stay at 860; `f32 *p = &mtx[i];
  p[0]; p[6]` 601. decomp-repair `subscript_constant_term_pointer_sum` (`*(mtx + i + 6)`) also reaches 0 from 860.
- Each alone from 1925: the literal 860, the rows 465.
- The `switch` matters at the end: m2c's `if (msg != 0) { if (msg != 3) return; .. } else { .. }` around the exact
  body scores 640, an `if (msg == 0) .. else if (msg == 3)` chain 720. decomp-repair rule
  `m2c_nonzero_return_ladder_switch` (#4707) writes it.

The frame: every array or record local is 8-aligned (hypothesis: BIGGEST_ALIGNMENT for BLKmode locals; the slots are
0x10, 0x38, 0x68, 0x78, 0x88 with a hole at 0x34), so m2c's `f32 sp10[3]; f32 sp1C[6];` is one 9-float array and
`f32 sp78[2]; f32 sp80;` one vector; a sibling arm's 9-float matrix also sits at 0x68 because both arms' arrays are
declared in their own blocks. Merging m2c's arrays at function scope gives a 0xC8 frame (4618 -> 4294).

From m2c's draft the library goes 7260 -> 6220 (`word_symbol_byte_offset`), and a 12-byte copy into the vector
(`__builtin_memcpy` or a record assignment) takes it to 4618; `symbol_stack_block_copy` refuses that run because two
of the vector's elements are written again afterwards (repair request 1797979438-afb9). The frame layout is request
1797979438-64f9.

One function; the edit scores are controlled (each judged alone and together on the same source).
