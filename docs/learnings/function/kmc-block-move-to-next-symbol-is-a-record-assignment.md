---
title: A block-move loop that ends at the next symbol is a record assignment, and its counter is unsigned (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 120-instruction loop over 12 entries of an N64 racing game. Each pass copies a 0x24-byte
global matrix into a frame buffer, updates a clamped float, rotates and scales the buffer and stores it beside three
other floats. The copy is GCC's block move (movstrsi): `lw` four words, `sw` four words, both cursors `addiu 0x10`, a `bne`
against a register loaded with `%lo` of the *next* symbol (`D_800DD504`, 0x20 past the source), then one tail word. The
loop compares `sltiu $v0, $s4, 0xC`.

The source change and measurements (the app's judge, `fast_judge` and `compile_and_diff`): the saved best (1585) spelled
the copy as a word-temporary `do` loop with an `end` pointer. Three edits, each measured alone from the final source:
- the copy as one record assignment, `typedef struct { f32 m[9]; } Mtx3f; extern Mtx3f D_800DD4E4; sp10 = D_800DD4E4;`:
  1585 -> 280 alone (no spelling of the loop gives the compiler's own block move);
- the counter `u32 i` (the target's `sltiu`; m2c's draft had it `u32`, a search had made it `s32`): worth 200;
- `sp38[1] = p[3]; sp38[2] = 0.0f;` in that order: worth 80.
All three together are exact. The callee also got its matched two-argument prototype in place of m2c's four arguments.

What the library does with it: from the app's m2c draft (7252) prove_chain with all families stalls at 1080 after 1,500
variants. With the copy written as the record assignment (4972) the existing families alone reach 0 (stack_run_array,
goto_forward_else, stepped_giv_unreduce, word_symbol_byte_offset, store_value_before_stores). decomp-repair #4269 adds
`m2c_block_move_symbol_end_struct_copy`, which sizes the record from the two `D_` names,
`struct { s32 w[(0x800DD504 - 0x800DD4E4) / 4 + 1]; }`. The same PR gives `sltiu_loop_counter_unsigned` a site for
decimal limits (`i < 12`), which it had missed because its pattern took one decimal digit only.

Failed experiments: none needed; the struct assignment was the first hypothesis from the diff.

Controlled evidence: one function, every edit measured alone and together with the app's judge.
