---
title: SN64 draw routine near-match driven by which C variable holds which value
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A 1,537-instruction N64 draw routine in a PSX port (its GTE emulated in C: an `s32` 4x4 matrix, `(m*v)/4096 + t`),
frame 0x1B8 saving ra, fp, s0-s7. Three modes: a marker loop, two object-culling loops that fill two pointer lists,
and three texture-reload loops (`for i < 32` / `for j < 16`, calling a loader with `(s16)i, j, (s16)i, j`). Judged
with the function's own profile, SN64 GCC 2.7.2 `-G0 -mips3 -O2 -mgas -meb -mhard-float`.

The source change, and the measured result before and after (scores, the judge used):

App judge (`fast_judge`, then `setup.py try`): m2c draft 62076 -> clean typed rewrite 17554 -> 65.

- In-body matrix transforms through `src`/`dst` pointer locals, not inline helpers: an inlined helper's pointer
  parameter with a constant equivalent folds to direct `%lo(sym+k)` loads and loses the hoisted matrix base
  (24092 with helpers, 10518 without). Field-wise save/restore of the camera instead of a struct copy.
- `count` and the texture loop's value in one variable put it in a saved register (2581 -> 2255): the frame grew to
  0x1B8 with fp, as the target's.
- Marker loop `mk = D + 1; for (i = 0; i < n; mk++, i++) { mk->x ... }` written `mk[i].x` (1 giv instead of a
  biv plus a reduced giv at +0xE): 2205 -> 1295. `D[i + 1].x` scored 3910. Now the decomp-repair family
  `header_cursor_field_index`.
- Culling test `D / 4 - w < cam->view.z` written `cam->view.z > D / 4 - w` (the pointer's `lw` before the
  division's `bltzl`): 1295 -> 1035 each site, 775 both. Now `conjunct_relational_mirror`.
- The rest was register webs, found by small grids (64 + 54 + 20 + 192 variants of which variable each value
  lives in, judged one at a time): separate variables for the texture value in loops 1-2 (`t`), the hoisted
  `(s16)i` casts left to the loop pass, mode 3's `w` renamed (`dr`), mode 2's count in the variable that is mode 3's
  second count: 490 -> 170 -> 80 -> 65.

What still differs at 65: mode 3's two counts swap s2/s3 with loop 3's value/cast, and loop 3's `lh` lands in a1
(the target a0). Reading global.c: allocation is by `floor_log2(refs) * refs / live`, pass 0 only reuses registers
already used (local-alloc's end-block constants occupy s0-s3), and `expand_preferences` gives the loaded temporary
the a1 copy preference of whatever it is copied into when that variable is also a `func(list, count)` argument. The
target's loop-3 temporary has no a1 preference, so its partner is not the count passed in a1; no variable layout
tried reproduces both. Hypothesis, unconfirmed: the original keeps the count live across a call by a shape not yet
found.

Failed experiments that would otherwise be repeated:

- Inline helper functions for the transform (20942-24092), goto/do-while texture loops (1090-1960), one shared
  `list[count++]` site per mode through `goto` (1811-2090: the block layout changes), `s16` count variables
  (sign extensions appear), declaration-order permutations (no effect on global priorities).

What is controlled evidence and what is one function:

One function. The two library families are each proved on its pre-fix source (their children score as above).
