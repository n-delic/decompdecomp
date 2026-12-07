---
title: A 790-instruction race task 857 -> 0: a call's countdown sunk, a field read after its sibling stores, a record table declared flat
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 790-instruction N64 race-actor task (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`), continuing
`docs/learnings/finding/stored-field-reread-and-field-symbol-tables.md` (34999 -> 857). The last rows were all order
and stack: a `u16` countdown (spilled to the stack) decremented before a call's argument loads where the target
decrements after them (store in the `jal` delay slot); one missing re-read of `obj->pos.x` in a finish loop; and two
loop-hoisted, spilled invariants `idx * 2` and `idx * 8` in swapped stack slots (0xBC / 0xC4).

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge (`fast_judge.py`, confirmed with `compile_and_diff`):
1. `countdown--; call(obj, row.speed, obj->rot, 0);` -> `call(...); countdown--;` (the call does not read it): 857 -> 547.
   The decrement's spill load/add sink below the argument loads and its store fills the delay slot.
2. In the finish loop, `obj->pos.x = D.x; edge = obj->pos.x + K + g; obj->pos.y = D.y; obj->pos.z = D.z;` -> the three
   stores first, then `edge = obj->pos.x + ...`: 547 -> 387. The read after the sibling stores is reloaded from memory
   (the target's `swc1; lwc1` of the same field); between them cse forwards the stored register.
3. `extern RcTrackIds D_80123538[];` (`{ s32 run; s32 finish; }`) read as `D_80123538[idx].run` / `.finish` ->
   `extern s32 D_80123538[];` read as `D_80123538[idx * 2]` / `D_80123538[idx * 2 + 1]`: 387 -> 0. Only the `.finish`
   read matters (flattening it alone with `.run` through a cast also gave 0). Reload gives spilled pseudos stack slots
   in pseudo-number order; the flat `ARRAY_REF` index `idx * 2 + 1` changes the pseudos expansion makes, so the
   `idx * 2` invariant of the later `D_80123BCE[idx]++` (a `u16` table) takes the lower slot as in the target.
   decomp-repair `record_array_flat_decl` proposes this rewrite.

Failed experiments that would otherwise be repeated:

- `((s32 *) D_80123538)[idx * 2 + 1]` (cast, the `flat_member_subscript` shape inline): 387; with a local index
  (`member_flat_subscript`'s child): 1777. The declared element type is what matters, not the arithmetic.
- `D_80123538[idx][1]` with `extern s32 D_80123538[][2];`: 387.
- `D_80123BCE[idx] += 1`, `= ... + 1`, `(*(D_80123BCE + idx))++`, `(&D_80123538[idx])->finish`, a temporary for
  `getTableItem`'s result, swapping `idx`/`start` declarations: all 387.
- `if (--countdown == 0)` after the call: 1007; `do { countdown--; } while (0);`: 2502; the decrement as a comma
  argument: no change. Wrapping the `pos.x` store in `do { } while (0)`: 2880; a whole `obj->pos = D;` copy: 3645.
- `prove_chain.py --families all` on the 387 source: no child of 400 judged improved.

What is controlled evidence and what is one function:

One function, matched in the app. Step 3's mechanism (slot order follows pseudo numbers) is read from the `-dg` dump
(`reload` stored pseudo 497 = `idx * 8` at 188 and 537 = `idx * 2` at 196 before the change); the rewrite is offered
generally by `record_array_flat_decl`, untested on other functions yet.
