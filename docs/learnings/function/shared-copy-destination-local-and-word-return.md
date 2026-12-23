---
title: Six record copies through one destination local, and a byte callee's result stored whole
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-23
---

A 567-instruction N64 function that fills the next entry of a 0x74-byte record table and copies one 0x200-byte block to
six destinations, each loaded from a lookup call's result. m2c writes every copy as two word loops behind a
`(src | dst) & 3` test. KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile; scores from the app's
judge-worker, the last one confirmed by the app.

The source change, from the saved m2c draft (36499):

| source | score |
| :-- | --: |
| typed rewrite: the table as a record array, each copy a struct assignment of `struct { u8 b[0x200]; }`, a colour word as four 8-bit bitfields, `return n++;` | 1685 |
| the spawn call's `s16` result and the pool pointer in locals, not read back from the table | 625 |
| the prototype of a callee that returns `u8` declared `s32` (the target has `sw $v0` with no `andi`) | 525 |
| the first five copies as `dst = *(Blk **) (..); *dst = *src;`, the sixth inline | 105 |
| all six through the same `dst` | 0 |

Why one shared local matters (cc1 dumps and cse.c): the block move copies the destination's address into a cursor of its
own. `make_regs_eqv` makes the pseudo with the later last use the first of the pair's quantity, and `cse_insn`'s
"(set REG0 REG1)" step points the load straight at that one. Inline, the cursor outlives the address: `lw $a3, 0x14($v0)`.
A `dst` that a later copy uses again outlives the cursor and is kept: `lw $v0, 0x14($v0); move $a3, $v0`. At the last copy
the cursor wins again, which is why the target's sixth copy looks different although its C is the same. So a run of copies
where only the last lacks the `move` says "one local, reused".

Failed experiments that would otherwise be repeated: a block-local pointer for each copy, `{ Blk *d = ..; *d = *src; }`,
compiles like the inline form (525).

Repairs: decomp-repair rules `struct_copy_shared_destination_local` (525 -> 0) and `stored_whole_result_word_return`
(625 -> 525). `block_move_struct_assign` makes no child on the draft because its unaligned arm is typed `M2C_UNK`; with that
type spelled `s32` it converts four of the six copies (36499 -> 15759). Both limits are on the repair list.

What is controlled evidence and what is one function: the scores are one function; the cse decision was read in the
compiler's source and seen in the dumps of the inline and shared forms.
