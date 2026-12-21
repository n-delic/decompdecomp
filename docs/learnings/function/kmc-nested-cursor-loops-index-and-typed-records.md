---
title: m2c's nested cursor goto loops were for/for over [][21] tables and a typed record read (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 57-instruction N64 leaf (a racing game's per-player table fill), `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, the
function's own profile. The saved best was m2c's form: an outer goto loop over the players with a byte offset stepped by
0x30, a value stepped by 0x2A and three byte cursors stepped by 0x15; an inner goto loop with a counter to 21 and copies
of the three cursors stepped by 1, storing `t1 + j`, `t1 + (j + 21)` and a byte read
`M2C_FIELD(*(s32 *)(T + off) + j * 8, u8 *, 0x53A)`. It scored 10 with an `s32 __frame_pad;` scaffold for the 8-byte frame.
The last two rows: the target ties the pointer sum to the loaded base (`addu $v1,$v1,$v0; lbu $v0,0x53a($v1)`), ours to
the shifted index.

The source change, and the measured result before and after (scores, the judge used):

Written as the loops the cursors came from, with the cursor steps as declarations (fast_judge, confirmed by the app's
`compile_and_diff`: matched):

    for (i = 0; i < playerCount; i++) {
        for (j = 0; j < 21; j++) {
            A[i][j] = i * 42 + j;
            B[i][j] = i * 42 + (j + 21);
            C[i][j] = gTable[i].obj->e[j].v;
        }
        gFlags[i].v = (gTable[i].obj->flags >> 20) & 1;
    }

with `u8 A[][21]` (the cursors' 0x15 step), records of 0x30 bytes for the two arrays indexed by the 0x30 offset, and the
pointed-to record's `struct { u8 v; u8 pad[7]; } e[21]` at 0x53A (the `j * 8` scale) and a `u32` at 0x14. 10 -> 0; the
frame comes back without the pad local.

Each part measured on its own:
- the same loops with the record read left raw (`*(u8 *)(*(s32 *)((u8 *)T + i * 0x30) + j * 8 + 0x53A)`, the M2C_FIELD
  form, or `(*(u8 **)&T[i])[j * 8 + 0x53A]`): 925. The typed member read is required.
- `i * 42 + j + 21` (m2c's `temp = j + 0x15` inlined without its parentheses): 105, one more `addu`. Keep the grouping.
- the inner loop as `j = 0; do { ...; j++; } while (j < 21);`: also 0. The loop keyword does not matter here.

Failed experiments that would otherwise be repeated:

In the cursor form, nothing gets below 10. A separate shift local, `j << 3`, a user pointer `bp = load; bp += j << 3;`,
or a typed record through the byte offset all tie the sum to the base but put base and shift in each other's registers
(30): in the block every local quantity has priority 1.0, so local-alloc takes them in birth order and the base, born
first, takes `$v0`. A grid of 100 placements of the offset and base statements in the body: 10, 30, 180 or 190.
`prove_chain --families all`: no child of the first 400 of 1740 improves on 10. None of pointer_walk_index,
stepped_induction_index, real_loop_unreduced, array_cursor_counter, induction_reverse_reduction or strided_table_loop
produces a child: they take one-level `do { } while` loops whose cursor starts are loop-invariant, and these are nested
m2c gotos whose inner starts are the outer cursors. Repair request 1797893759-dc48 (siblings 33a2, 3bfa, 2d24).

What is controlled evidence and what is one function:

One function. The priority tie and birth-order reading come from this function's `.lreg` dump (`passes.py`); the claim that
the index form changes which quantity is born first is a hypothesis.
