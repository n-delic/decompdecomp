---
title: IDO, a saved best with a stack array at -O2 (`s32 sp0[2]`) is plain locals at -g3 -O1 (160 -> 0)
kind: function
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- A 21-instruction leaf in an N64 game: a halfword parameter indexes a byte table reached through two pointers. It stores
  both pointers to its 8-byte frame (`sw $t8, 0($sp)`, `sw $t2, 4($sp)`) and never loads them back. Its saved C was for
  `-O2 -mips2` (380): a word parameter masked first, and `s32 sp0[2]`, an array so that uopt keeps the stores.
- Under `-g3 -O2 -mips1` that C scored 160 with only the parameter's `andi` too late. It looked like an order problem at the
  right level, but the level was wrong: under `-g3 -O1 -mips1` the same C scored 1347 and simple C was exact.

The tell: a leaf that stores its values to the stack and never reads them, with an epilogue that has a filled `jr` slot. At
`-O1` each local has a stack home and ugen reuses the register inside the block, so the stores need no array. When a best
holds an array only to keep such stores, rewrite it with plain locals before comparing levels: the array C hides `-O1`.

The source change, and the measured result before and after (scores, isolated judge, then 0 recorded by the app):

    s8 f(s32 arg0) { s32 sp0[2]; s32 t; arg0 &= 0xFFFF; sp0[0] = ..; sp0[1] = ..; t = sp0[1]; return *(s8 *)(arg0 + t); }
    s8 f(u16 arg0) { s8 *sp4; s32 *sp0; sp0 = T[slot]; sp4 = (s8 *)sp0[row]; return sp4[arg0]; }

| flags | array C | array C, `u16` parameter | plain locals, `u16` parameter |
|---|---|---|---|
| `-O2 -mips1` | 380 | 495 | 1365 |
| `-g3 -O2 -mips1` | 160 | 105 | 1040 |
| `-O1 -mips1` | 1646 | 1405 | 380 |
| `-g3 -O1 -mips1` | 1347 | 1280 | **0** |

- decomp-repair reaches 0 from the array C by itself once the profile is right (`prove_chain.py`, two runs, as the first
  stopped at its 400-variant cap): `array_element_scalar_split` 277, `late_declaration_nest` 118,
  `single_local_copy_inline` 5, `base_offset_member_index` 0. No new repair was needed, only the level.

Failed experiments that would otherwise be repeated:

- At `-g3 -O2`: a `u16` parameter adds `sw $a0, 8($sp)` (105), `register u16` too; `(u16)`, `u32` and subscript forms of
  the masked word parameter keep the late `andi` (165); a struct of the two pointers loses its stores (1040).

What is controlled evidence and what is one function:

- One function. Why uopt moves the `andi` at `-O2` was not traced.
