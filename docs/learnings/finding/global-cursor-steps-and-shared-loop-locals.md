---
title: global cursor steps and shared loop locals
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 643-instruction N64 particle renderer, SN GCC 2.7.2 `-G0 -mips3 -O2 -mgas -meb -mhard-float`. Per particle it
writes four 16-byte vertices through a global vertex cursor and records (texture key, palette key, vertex address) in
a stack array; afterwards an exchange sort over that array and a draw loop that loads the texture when the key changes.

The source change, and the measured result before and after (scores, the judge used):

All scores from the app's judge worker, isolated (`fast_judge.py`, the function's own profile).

- Vertices through a local copy of the cursor with the cursor re-published between them (`vp = G; vp[0].y = ..;
  G = &vp[1]; ..`): the compiler held three of the four publications back to the end of the call-free block. Writing
  the records through the global itself, with `G++` between them and each later record's first member stored the way
  the block's first store spells it (`*(s16 *)G = ..`), put each publication right after the next vertex's first
  load as the target has it: 2580 -> 2040. With `G->x` for that member instead it stayed 2580. Family:
  `global_cursor_record_steps` (decomp-repair #3088).
- The sort's swap temporaries and the draw loop's per-record locals (each set from the same `rec[i].field`) as one
  set of function-level locals: 2040 -> 1975, and after a prove_chain run (1565) -> 1480 (all three pairs), 1455
  (the pointer pair left out). One pair at a time scored 2040/2045, so a greedy chain never got there. Family:
  `sibling_block_role_share` (decomp-repair #3092).
- The colour halfwords (`v->rg = (r << 8) + g;` per vertex, `r`/`b`/`g` u16): the target zero-extends `r` before
  `sll 8` but adds `g` unextended. Combine drops a zero-extension whose value only reaches a halfword store inside
  one insn, not across a word pseudo, so the shift lived in a word local and the sum did not: `s32 rs, bs;
  rs = r << 8; bs = b << 8;` once before the stores, `->rg = rs + g`: 1440 -> 1185 (`b` alone 1280, `r` alone
  1675; the whole colour word in an `s32` local zero-extends `g` too, 1790). Family: `repeated_narrow_shift_stage`
  (decomp-repair #3099). `dead_local_stage` found a per-statement version earlier (2255 -> 1675 on a macro-shaped
  variant).

- prove_chain from there (`block_local_second_value`, `indexed_member_store_swap`): 1115, the app's saved best when
  this was written. What still differs is the allocation around `page` (below) and the registers that follow from it.

Failed experiments that would otherwise be repeated:

- `rec.a = tile + ((s16)page << 4)` (and `* 16`, `page * 16`, `s16 page`) instead of re-reading `tex->page`: 1854,
  1664, 1854, 1854 from 1455, and 1584, 1394, 1584 from 1185, although the target re-reads the spilled `page` there.
  The target spills `page` at sp+0x296; with `(s16)page * 16` the allocator keeps `page` in a register instead (no
  spill, frame 0x2b8 not 0x2c0, the `0x1FFFF` rounding constant moves from `t8` to `s7`). `s32 tile`: 1634.
- The sibling's material-block spelling (u16 `u0 = u2 = tex->uv[frame].u`, `s16 id`): 3690 / 3295 from 2580.
- Moving the vertex `z` store after `y` in the member form: 2830, 7805.

What is controlled evidence and what is one function:

One function. Both families' evidence is the measured score on this function and its siblings' shapes; no
controlled regression test beyond the families' unit tests.
