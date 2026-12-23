---
title: a relocation handle resolved in two statements keeps the dead bit 16 test
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

One GBA function (86 instructions, `ldrh r3, [r3]; adds r3, r3, r0` after `cmp r3, #0; beq`) resolves a relocation handle
in a `u32` local. `old_agbcc -mthumb-interwork -O2`, the function's own profile.

Source change, scored with the app's judge: `p = *(u16 *)p; p += base;` gives `ldrh r1, [r3]; adds r3, r1, r0` and the
wrong register for the parameter (85). Adding the game's dead test between them,
`p = *(u16 *)p; if (p & 0x10000) p = 0; p += base;`, compiles to nothing and is exact (0).

Failed experiments: one-statement sums, the sum in either order, a `u16` temporary (85 each); `do { if (!p) break; ... }
while (0);` around it (10, the `ldrh` register still wrong); clearing `base` in the dead test (85).

Controlled: the one-line change on this function. decomp-repair rule `thumb_handle_resolve_two_statement_dead_test` (#5146).
