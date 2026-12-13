---
title: global snapshot local read by name
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

An N64 function of 1,768 instructions (SN64 GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb -mhard-float`): a slot table is
cleared from a global start index, filled from a linked list of meshes (each slot `id % 100 + start`), then two passes
over 0x30-byte quads rotate the four corners of each quad (and its UV record) until a corner meets the mesh's points,
and swap quads into mesh order. Its saved best was m2c's draft at 230,693.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (`fast_judge.py`, the app's scoring), then the app's judge for each saved step:

1. Quads as a struct of `u8[4]` byte arrays and `s16` points (struct alignment 2), each word written as a scalar
   `*(u32 *)q->c0 = *(u32 *)tmp.c1;`. A field of a struct whose alignment is below the field's mode goes through
   `extract_bit_field` (unaligned `lwl`/`lwr`), while a scalar `*(u32 *)` store is a plain `sw`; the target has both.
   The scalar spelling also gave the target's interleaving of loads and stores (2.7.2's `true_dependence` treats an
   in-struct and a varying reference as not aliasing). 230,693 -> 10,922.
2. A 16-byte array declared before the quad temporary (`u8 pad0[16]; Quad tmp;`) puts the temporary at the target's
   frame offset. Unexplained: kept as scaffolding. -> 2,770.
3. The UV pointer as `s16 *` with its count read through it, and the loops' counts fixed -> 2,145.
4. After the search loop, the recomputed UV pointer before the quad pointer -> 1,325; the UV pointer as
   `uvp = (UV *)uv + uv[-2]; uvp += j;` -> 1,275.
5. In pass 2, the quad pointer as `q = obj->unk20; q += j * sizeof(Quad);` instead of one sum -> 530 (the q/j
   register priority swap the allocation report showed, x1.15 needed, resolved); the same split after the search
   -> 510; the `q +=` moved after the `if (unk32 == 10) uvp = ...;` block in both arms -> 390. The library's
   `load_sum_split` took only a word or a number after the `+`; it now takes a scaled index (`j * sizeof(Quad)`) and
   offers every site of one variable together. Run on the 1275 source, its child splitting q's four sites judges 510;
   any one site alone stays at 1,265-1,285, and all seven sites (q's with `slot` and `flag`) 650. Moving the `q +=`
   past the `if` block (510 -> 390) is not offered by any family yet.
6. m2c's `count = D_801EB4C0; base = count;` with `base` read in the list loop: `base` removed and the global read by
   name at each use -> 0. The target loads the list head before the global and sets the `sll` before the `move`;
   with the extra local, the copy was a register move of its own pseudo, scheduled first. This step is the
   decomp-repair family `global_snapshot_inline` (RetroReversing/decomp-repair#3154): run on the 390 source it proposes exactly this child, which judges 0.

Failed experiments that would otherwise be repeated:

- Reordering `m = D_801DD08C;`, `count = ...;` and `base = ...;` (eight orders, with `base` as `s16`, `s32`, `u16`):
  no change at 390, or worse. Only removing the local moved the loads.
- `count = D_801EB4C0 + m->id % 100 + 1;` (without the parentheses) after step 6: 205.
- 128 variable splits of the pass-1 locals and four flag spellings for the q/j priority: best 2,135; the fix was the
  `q +=` split in pass 2 (step 5), not pass 1.
- `uvp = &((UV *)uv)[uv[-2] + j];` and `uvp = (UV *)uv + (uv[-2] + j);`: 3,652.
- `#pragma pack` is refused by the judge; a packed struct for the words made byte-by-byte code (an earlier note).

What is controlled evidence and what is one function:

All of it is one function. The library family's unit tests are made-up C; the match itself is the evidence that the
snapshot local changes the schedule. The 16-byte pad has no explanation from the compiler source yet.
