---
title: A 1384-instruction car-steering function built with -O1 -fexpensive-optimizations -fforce-mem
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1 -fexpensive-optimizations -fforce-mem
evidence: verified
date: 2026-12-02
---

What the function looked like and the exact compiler and flags: an N64 racer's CPU steering update (KMC GCC 2.7.2): it
picks a point on the track path from three path tables (`switch` on a lane, four arms each), asks an edge-intersection
helper for a fraction, blends three weight tables, takes two angles, steers by a clamped table value, then walks the
seven cars and sets boost flags in a 15-case `switch`. The saved best (an m2c draft tuned for `-O2`) scored 81692; a
clean rewrite scored 32214 at `-O1`, and the profile that fits is `-O1 -fexpensive-optimizations -fforce-mem` (no
scheduler, as the app's prologue check said). The signals, read from the target:

- each `t * dx + x0` multiplies into a temporary (`mul.s $f0`) and adds into the variable: stmt.c
  `preserve_subexpressions_p` returns 1 under `-fexpensive-optimizations`, so expand gives no subtarget (plain `-O1`
  multiplies straight into the variable);
- every float comparison loads the memory operand before the constant (`lwc1; lui; mtc1; c.lt.s`): expr.c
  `compare_from_rtx` forces both operands into registers in order only under `-fforce-mem`;
- `addu $d, $prod, $base` for `&p->f[i]` is then the index-first sum (`(T *)(i * size + (u32) p->f)`), since force-mem
  makes the field a register before optabs.c's commutative swap.

The source change, and the measured result before and after (the isolated judge, `fast_judge.py --toolchain
gcc-2.7.2-kmc --replace-flags=...`), one named edit at a time:

| edit | score |
|---|---|
| clean rewrite, `-O1` | 32214 |
| `case 0: default:` for the arm the dispatch tree reaches for 0 (root 1, not 2) | 28994 |
| the count loop's arms each written whole (`npt = &path[nnode->n1]; nnode = &nodes[nnode->n1];`), cross-jumped | 24134 |
| one float variable for three disjoint values (an argument, the offset, the steering angle, the loop's angle) | 23639 |
| `-fexpensive-optimizations` (trial) | 20009 |
| `u16` parameter (the copies at entry in the target's order) | 19999 |
| `-fforce-mem` (trial) | 18179 |
| a table read written in each conjunct instead of a local (`T[x][i] < 300.0f && T[x][i] > 100.0f`) | 13709 |
| `(s16) opos` with `s32 opos` (the sign extension at each compare) | 14899 then |
| nested `if` before `ang < 20.0f` in five `&&` chains (fold_truthop merged the simple-operand test into `&`) | 8984 |
| `myPos = x; myPos -= y * 100;` (load first) and `opos = -(y * 100) + x;` (product first) | 8564 |
| `wx = a * p; wx += b * q; wx += c * r;` (more references on `wx`; global.c gives it `$f28`) | 4379 |
| `gameState != 9 \|\| d < 4.0f` as `if (gs != 9) speed = K; else if (d < 4.0f) speed = K;` | 3634 |
| `if (m == 1) {A} else if ...` as `if (m != 1) {...} else {A}` | 2924 |
| `extern volatile u16 gameState;` (`lhu; andi; li; bne`) | 2649 |
| the abs-and-add written in each steering arm | 2009 |
| the second arm's sign test written per path (`if (P) { if (a > 0) .. } else { if (d > 0) .. }`) | 1189 |
| `do { iz = -dx; } while (0);` after the copy `dz = ix;` (local-alloc `optimize_reg_copy_1` stops at a loop note) | 979 |
| index-first sums for the twenty path-table addresses | 454 |
| `ix = dx * f; ix += x2;` (and `iz`), `dist = ix * ix; dist += iz * iz; dist = sqrtf(dist);` | 284 |
| `T[(s32) r]` instead of `k = r; T[k]` | 274 |
| `turn = -tbl[(s32) d]; turn *= sign;` | 259 |
| `u16 k` in the boost switch: the loop's RTL length decides the tie between two hoisted float constants | 209 |
| the fence extended over the helper call (refs inside it count double: `x` and `z` outrank the lane id) and `*&D[id].px` for the two position reads (an extra frame slot) | 120 |

Two compiler facts worth knowing elsewhere:

- global.c's priority is truncated to an integer (`floor_log2 (refs) * refs / live * 10000`), and ties go to the lower
  pseudo number: two hoisted constants (20.0f and 100.0f, each used four times in a loop) swapped registers when the
  loop body was four RTL insns shorter, because 100.0f's shorter life then crossed an integer boundary.
- A one-shot `do { } while (0)` doubles the reference weight of everything inside it (flow.c `loop_depth`), so a call
  whose arguments are long-lived floats inside one changes the order of unrelated saved registers.

Failed experiments that would otherwise be repeated: `-O2 -fno-schedule-insns -fno-schedule-insns2` (35824), adding
`-fcse-follow-jumps`, `-frerun-cse-after-loop` or `-fcaller-saves` (each worse); `s32`/`u32` lane id (2269); the lane id
merged with the loop's position (3379); the id read after the index (864: a `move`, not the target's `lhu`); two
`switch` statements for the id (2794); `abs` as `if (!(v > 0)) v = -v;` (614, the target keeps the ternary's temporary).

What is controlled evidence and what is one function: one function. The flag evidence (subtarget, compare order) is
read from the compiler source and checked on this function only. The last rows (an `andi` on the lane id before the
`xor` compare, and one block's temporary in `$v1` for `$v0`) are open: see the function's notes.
