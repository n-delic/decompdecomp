---
title: A name-table search m2c drafts as two cursors and a goto loop
kind: function
compiler: KMC GCC 2.7.2 -g -O2
evidence: observation
date: 2026-12-22
---

A 30-instruction N64 lookup over a zero-name-terminated table of 12-byte records, KMC GCC 2.7.2 `-G0 -mips3 -mgp32
-mfp32 -O2 -g`. The m2c draft walks two `char *` cursors with `goto`s and steps the first one before the load, so it
reads the next record (the target's `addiu` is in the branch's delay slot). The draft scored 360 and no library family
improved it (101 children).

`extern R T[];` (record with the name first) and `for (i = 0; T[i].name != 0; i++) { if (strcasecmp(x, T[i].name) ==
0) { return &T[i]; } } return 0;` was exact at the first compile (360 -> 0). decomp-repair rule
`goto_name_table_two_cursor_for` (#4535) does this from the draft.

Failed: a pointer `for (e = T; e->name; e++)` 1630; the indexed loop over `extern s32 T;` with casts, or
`extern s32 T[];` subscripted `T[i * 3]`, 1510: the address is shared with the guard's load instead of `lui; lw
%lo(T)`. A guarded `do` loop through casts 881.

One function; not a controlled experiment.
