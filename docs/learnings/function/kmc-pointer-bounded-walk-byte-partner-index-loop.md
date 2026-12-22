---
title: A cursor walk bounded by its own pointer, with a byte-offset partner on a second global, is a counted index loop (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 53-instruction N64 sound routine, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (its own profile, unchanged). It clears
two voice slots: for each non-zero slot it stops the two sounds a table row names, then zeroes the slot and a word in a
second table. m2c wrote the outer loop as a cursor over the first global, bounded by the cursor itself, with a byte
offset stepped beside it for the second global:

```c
p = &gSlots; off = 0;
do {
    if (*p != 0) { ...; *p = 0; *(s32 *)((s8 *)&gOther + off) = 0; }
    p += 1; off += 4;
} while ((s32) p < (s32) (&gSlots + 2));
```

The target's tell is in the prologue: `lui/addiu $v0, gSlots; move $s1, $v0` (the base built in a temporary and
copied into the walk's register, after the hoisted `li $s4, -1`), and the end pointer `addiu $s6, $s1, 8` taken from
the copy. That is loop.c's reduced giv for `&gSlots[i]`, initialised from the base; a user pointer is built straight
into its own register.

The source change, and the measured result before and after (scores, the judge used):

The index loop, with both globals declared `s32 X[2]`:

```c
for (i = 0; i < 2; i++) {
    if (gSlots[i] != 0) {
        for (j = 0; j < 2; j++) { id = gTable[gSlots[i] * 2 + j]; if (id != -1) stop(id); }
        gSlots[i] = 0;
        gOther[i] = 0;
    }
}
```

Saved best (the walk plus search scaffolding) 205 -> 0 (fast_judge, confirmed by the app's compile_and_diff). The
m2c-style walk without scaffolding scored 1628. `D_80058220[gSlots[i]][j]` on a `[][2]` table was 365 (`sll 3` and a
separate `j * 4` term): the flat `T[v * 2 + j]` is the source. A `do { } while (i < 2)` with `i++` last and a kept
`held = table` pointer local are also exact: the index form alone is the fix.

Failed experiments that would otherwise be repeated:

prove_chain over all families on the saved best (400 judged of 1010): nothing below 205. decomprepair 0.6.1125
`propose` on the walk: 93 children, best 1041 (`do_while_goto_loop`); on the saved best 134 children, none below 205.
`pointer_walk_to_index`, `cursor_base_index_for`, `cursor_counter_index` and `byte_stride_walk_index_for` all need a
counter beside the cursor and don't fire. Queued for a builder as repair request 1797906628-3d3e.

What is controlled evidence and what is one function:

One function. The loop.c reasoning (a reduced giv initialised from the base by a copy) is a hypothesis from the
prologue's shape, not traced in the compiler's dumps.
