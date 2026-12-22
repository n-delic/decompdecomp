---
title: KMC 2.7.2 sprite-group loop: typed record subscripts, a word index local, entry reads in order
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 276-instruction N64 racing-game routine (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own profile,
unchanged). It reads two per-index floats and an object pointer. When the object is there it copies a position into
it and returns. Otherwise it scrolls the two floats, wraps them to 0..4 and walks 24 sprite groups. Each group is a
0x58-byte record (`s16 count; u16 flags; s32 pad; Elem e[4];`, 0x14-byte elements from +8), and the 24 groups are
reached through a pointer table. Each element gets a position, two `s16` screen coordinates and an alpha byte, picked
through an `s8 [24][4]` index table. m2c's draft steps four cursors: the group (`+= 0x58`), a follower for its flags
(`var_a2 = var_t2 + 2`), the element (`+= 0x14` from the group base) and the index row (`+= 4`, `+= 1`). The saved
best was that draft at 3985.

The source change, and the measured result before and after (scores, the judge used):

All scores are from `fast_judge` (the app's judge), confirmed in the app at 60 and 0:

- A typed rewrite from the target, with cursor pointers as m2c had them (`e = g->e; e++`, `idx++`, `row += 4`): 3272.
- The same with subscripts, `g->e[j].v.x`, `D_80094BCC[i][j]`, `g++` only: 832. loop.c strength-reduces the subscripts
  back into the target's walks: the element walk starts at the group itself (`move $a1, $t2`, stores at 8..0x1B).
- `s32 c = D_80094BCC[i][j];` instead of `s8 c`: 400. The target scales the `lb` result directly (`sll $v1, $v1, 3`).
  With `s8` it is sign-extended again (`sll 24; sra 21`). decomp-repair rule `initialized_narrow_index_local_widen`
  (#4471). m2c's function-scope `s8 temp_v1;` was already covered by `narrow_widening`.
- The entry: `f32 u = D_8014FD70[arg0]; f32 v = D_80134824[arg0]; Obj *o = D_80168F60[arg0];`, with no pointer locals
  and the stores written back as `D_8014FD70[arg0] = u;`: 0. With pointer locals the first `sll` was scheduled one
  slot early (60). From 400, prove_chain finds 0 by itself (`independent_statement_swap` twice, then
  `element_byte_address_sum`).

Ablation of the match (one aspect put back to m2c's stepped form each time): element cursor 1700, index cursor 1255,
row cursor 355, flags through their own cursor 280, entry through pointer temporaries 400, `s8 c` 432. `for` instead of
m2c's `do/while` made no difference (0).

Failed experiments that would otherwise be repeated:

- On the draft, the library's index conversions one by one and in every combination (`counter_companion_repairs`,
  `lockstep_cursor_index`, `stride_cursor_index`, `narrow_widening_repairs`): best 2465. All four plus the flags cursor
  folded by hand: 3230. Byte-offset subscripts don't reach the typed form. The records have to be typed (repair list
  1797957639-82bb).
- `arg0 + D_8014FD70`, `D_8014FD70 + arg0` or declare-then-assign at the entry: 60 each, the schedule unchanged.
- The order u, o, v: 340. o, u, v: 400. With `o->` for the later stores instead of `D_80168F60[arg0]->`: 560 to
  1155.

What is controlled evidence and what is one function:

One function. The `s8` -> `s32` index local is controlled: only that line differs, 432 -> 0 and 832 -> 400.
