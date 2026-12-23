---
title: A record cursor stepped twice a pass was an index counter (KMC GCC 2.7.2 -g)
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g
evidence: controlled
date: 2026-12-23
---

A counted loop that builds seven records reads a global array of vectors two at a time: the target keeps a cursor
register, stores it, then steps it by 0xC twice per pass (`addiu $s1,$s1,0xc` two times), and sets it up with
`lui`/`addiu` after the loop's other derived pointers (`move $s5,$s0` then the cursor). KMC GCC 2.7.2 `-O2 -g`.

The source change: a hand-walked pointer (`src = D; .. a = src; src++; b = src++;`) sets the cursor before those derived
pointers in every position it can be written, at any point before the loop. The index counter
(`j = 0` in the `for` header, `a = &D[j++]; b = &D[j++];`) lets the loop pass make the cursor itself, after the others.
Judged by the app's judge: 895 with the walked pointer, 555 with the counter; with a load-and-store of a later record
member also moved ahead of the constant stores after the loop (the `staged_store_rise` family), 0. The same pair with the
move alone, still walking the pointer, scored 180.

Failed experiments that would otherwise be repeated: the walked pointer set at six different places before the loop, and
in the `for` header, all scored the same.

Controlled evidence: one function; the decomp-repair rule `pointer_pair_step_index_counter` writes the rewrite.
