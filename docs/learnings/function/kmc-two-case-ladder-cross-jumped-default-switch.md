---
title: A two-case ladder whose default jumps to the last statement is a switch with a cross-jumped default (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 125-instruction N64 two-entry menu handler, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. After the confirm button's
sound, the target tests the cursor global with `beqz $v1, A` (the zero arm out of line, after the dispatch), then
`addiu $v0, $zero, 1; beq $v1, $v0, B` (delay slot `addiu $v0, $zero, 9`), then `j T; nop`, where `T` is the
`setMenuItemHighlight(cursor, 1)` call right before the epilogue. m2c drafted it as

```c
if (cursor == 0) { setMenuItemHighlight(0, 0); nextMenuState = 5; inited = 0; goto block_14; }
else { if (cursor != 1) { goto block_21; } nextMenuState = 9; goto block_14; } }
block_14:
    ...
block_21:
    setMenuItemHighlight(cursor, 1);   /* the function's last statement */
```

The source change, and the measured result before and after (scores, the judge used):

The ladder is a `switch`, and the goto into the later block is the default arm's tail, cross-jumped by jump2 into the
identical statement before the epilogue:

```c
switch (cursor) {
case 0: setMenuItemHighlight(0, 0); nextMenuState = 5; inited = 0; break;
case 1: nextMenuState = 9; break;
default: setMenuItemHighlight(cursor, 1); return;
}
```

660 -> 0 in one edit (the app's judge; byte-identical, recorded as matched). GCC 2.7.2 lays a two-case switch out as
a compare chain in case order (`beqz`, `beq`, `j default`) with the arms in source order after it; any `if`/`else`
spelling puts the first arm on the fall-through (`bnez`). decomp-repair rule `ladder_default_tail_switch`
(RetroReversing/decomp-repair#4206) writes it from m2c's shape.

Failed experiments that would otherwise be repeated:

An earlier agent reversed the `if`/`else` (840) and nested a `!= 0` form (660). The pinned library's
`prove_chain --families all` found no improving child in 400 judged; no module or rule (compare_tree_default_switch,
compare_tree_shared_label, goto_ladder_switch, embedded_if_tree_switch, ...) proposed the switch.

What is controlled evidence and what is one function:

One function, verified with the app's judge. The layout rule (small switch = compare chain in case order, cross-jumped
default tail) is GCC 2.7.2 behaviour seen here, not traced through `stmt.c`/`jump.c` dumps.
