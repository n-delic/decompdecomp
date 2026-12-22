---
title: a switch arm's two-level table lookup needs its row pointer and column read block-local (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 62-instruction N64 colour-index lookup, a five-arm `switch` on a display mode. Four
arms read a row and a column byte from one global record pointer and store `table[row][column]` (rows of 33 bytes) to a
byte global; jump2 cross-jumps their `addu; lbu` tails into one join. The target keeps the base pointer in the column's
register (`lw $a0; lb $v1, 0x412($a0); lb $a0, 0x411($a0)`); the saved best put it in `$v0` in three arms, register
rows only (60). Its fourth arm matched only through a search-made union holding the pointer and the column in one
variable.

The source change, and the measured result (the app's judge and `fast_judge`, the function's own profile):

```c
m = *(s8 *)(b_1 + 0x412);                /* function-wide m, x, p reused by every arm */
x = *(s8 *)(b_1 + 0x411);
p = (u8 *)(D_800D2524 + m * 33);
gColorIndex = p[x];
```
written as
```c
{
    u8 *p = (u8 *)(D_800D2524 + (*(s8 *)(b_1 + 0x412)) * 33);
    gColorIndex = p[*(s8 *)(b_1 + 0x411)];
}
```
in every arm at once: 60 -> 0. A variable referenced in several blocks is a global pseudo, so the reused `m`, `x`, `p`
are coloured by global.c after local-alloc has already given the arm's dying base pointer the first free register,
`$v0`. With the row pointer and the row value local to the arm and the column read at its subscript, the column load
comes after the row sum and takes the base's register as it dies. Clean form, also 0: `{ s8 *b = gLookupTableA; u8 *p
= &T[b[0x412] * 33]; gColorIndex = p[b[0x411]]; }` with `extern s8 *gLookupTableA; extern u8 T[];`.
decomp-repair rule `arm_row_lookup_block_local` (#4035) writes it from the saved best in one child.

Failed experiments that would otherwise be repeated:
- `T[b[o1]][b[o2]]` on a `u8 T[][33]`: 2765 (the arms' table address is kept to the tail and cross-jumped differently).
- One shared `char *b` for all arms: 80; the same, with the row pointer scoped: 0 (the base may be shared).
- The column inlined at its subscript only (`p`, `m` still function-wide): 190.
- The row pointer scoped with `m` still function-wide: 900 (the column load is scheduled after the `sll`).
- Everything scoped but the column read into a local before the row sum (`s32 i = b[o2]; u8 *p = ...;`): 80; read
  after the row sum (`u8 *p = ...; s32 i = b[o2];`): 0.
- `prove_chain --families all` (400 of 788 children) and the current library's 171 proposals: nothing below 60.

What is controlled evidence and what is one function: one function, every variant judged with the exact judge; the
order and scope findings were each varied alone against the exact source.
