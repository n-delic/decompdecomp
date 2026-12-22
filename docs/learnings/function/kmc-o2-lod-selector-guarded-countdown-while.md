---
title: KMC GCC 2.7.2 -O2, a level-of-detail selector: a typed rewrite, a > 0 guard over a != 0 count-down, and an if/else default
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 343-instruction N64 level-of-detail selector (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`). It looks up a 0x34-byte LOD record
(`s32 count;` then four 12-byte entries `{ u16 item; u16 flags; f32 dist; Gfx *dl; }`) through a pool table indexed by `id >> 10`.
It picks a level from a distance (`vec3LengthXYZ` of a `Vec3` frame local, passed as three floats, the third in `$a2`), and then
writes prim/env colour, geometry-mode, display-list and other-mode packets through a `Gfx *` whose address goes to two callees.
The saved best was m2c's draft at 5745. It had five parameters where the target reads six (`0x68($sp)` and `0x6C($sp)` are the
fifth and sixth, so `$a3` is an unused fourth), and an eight-argument prototype for the three-float callee.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge`, then `compile_and_diff`) throughout.
- A typed rewrite written from the target: records for the LOD table, the object and the pool table, a `Vec3 d;` local (the
  target stores the three differences to `0x18..0x20($sp)` and reloads `arg1->body` after each store), six parameters, and the
  packets as `{ Gfx *g = gfx++; g->w0 = ..; g->w1 = ..; }`. That gave 5745 -> 1391 at the first compile.
- `lod->e[level]` read in place, with no `LodEntry *entry` local. The target recomputes `lod + level * 12` after the calls,
  and the local kept that sum in a saved register and added an extra one (1391 -> 1365).
- `ret = 1;` after the last `if`, not before it: reorg copies it into that `if`'s branch slot and leaves a second
  `addiu $s4, $zero, 1` after the call (110 -> 0 alone; library: `update_after_guard_all`).
- `if (pal != NULL) { tbl = NULL; } else { tbl = T[id >> 10].ptr; }`, not `tbl = NULL; if (pal == NULL) { tbl = ..; }`. In the
  default form, cse (skip-blocks) carries the entry's `flags` load and address across the join, while the target reloads both
  after it (1055 -> 0 alone). `if (pal == NULL) {..} else { tbl = NULL; }` keeps an extra `j` (200). Library: `default_into_then`.
- `if (level > 0) { while (level != 0 && D < lod->e[level - 1].dist * scale) { level--; } }`, not
  `while (level > 0 && ..) { level--; }`. GCC rotates the `while` and copies its exit test to the bottom (`bgtz`). The target
  guards with `blez` and tests `bnez` after `move $s1, $v1` (200 -> 0 alone). No library family had it: an uncapped
  `prove_chain --families all --max-judged 0` judged 1391 children and none improved. It is now the JSON rule
  `positive_guard_nonzero_countdown_while` (decomp-repair #4628).

Failed experiments that would otherwise be repeated:

These are the loop spellings tried with everything else final (the `tbl` edit not yet made, so their floor was 200):
- `while (level > 0) { if (!(..)) break; level--; }`: 400.
- `if (level > 0) { do { if (..) level--; else break; } while (level != 0); }`: 200, as good as the guard form.
- `for (i = level - 1; i >= 0 && ..; i--) level = i;`: 870.
- `while (level > 0 && ..) { level--; if (level == 0) break; }`: 610.
- Index forms through `i = level - 1` with a `break` at zero: 1925.

What is controlled evidence and what is one function:

Each of the three late edits was measured alone, starting from the matched source, by putting it back. The loop shape's cause
(rotation copies the `while` test, so a bottom `bnez` needs a `!= 0` test inside a `> 0` guard) follows from loop.c's
rotation and holds for any GCC 2.7.2 count-down. The `if`/`else` default against cse's skip-blocks is seen on this one
function only.
