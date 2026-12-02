---
title: A 3990-instruction track-validation walk: clean -O1 rewrite, split record array, chain-tail lookup
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
evidence: verified
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's track-editor validation (3990 instructions, 25 calls to one helper). It walks the placed track
from the start block, checks each step's direction, height (0/0x3C/0x78) and piece kind against per-direction rule
tables, copies every visited point into three local arrays (a 0x240-byte cell map, `u16 links[200][4]`, 5-byte
records `[200]`), then clears unreferenced cells and copies the arrays back. The saved best (280369) was an `-O2` m2c
spelling; the function is `-O1` like its matched neighbours: `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1`, applied for
this function only through a `compiler_experiments` trial and `suggest`.

The source change, and the measured result before and after (scores, the judge used):

The app's own judge (`fast_judge.py --toolchain gcc-2.7.2-kmc --replace-flags='-G0 -mips3 -mgp32 -mfp32 -O1'`), from a
plain rewrite generated per direction (four copies of one rule block with each direction's ranges):

- Write each range test the way the target folds it: gcc 2.7.2's `fold` merges only `x >= a && x < b` pairs
  (`range_test`), never two adjacent ranges, so `(kn - 5) < 11` is one written range `[5, 0x10)` and
  `kind < 5 || .. || (D | kind == F)` is a chain whose last two terms became a non-short-circuit `|`. Spelling each
  direction's ranges exactly as merged in the target: 49087 -> 28997.
- Failure-first tests where the target branches to the failure (`if (!(IN || kind == F)) fail; else ...` gives
  `xori; sltu; and; bnel ..fail`): 28997 -> 14987. A geometry test written `if (x != nx || y != ny + 1) fail; else`
  leaves a label before the arm, so cse reloads instead of reusing the compared fields: 56502 -> 49087.
- `cur = next; next = trackPointIndexByCell[x + y * 24]; f(cur, next, &x, &y);` instead of passing the lookup
  directly: `next`'s extra set and use lift its flow.c count so global.c gives it `$s5` and `kindNext` `$s6`
  (6415 -> 3155, decomp-repair `freed_local_call_stage`).
- `cell = T[i].x; cell += T[i].y * 24;` (the sign-extension lands in `cell`'s `$a3`): 3155 -> 1965
  (`narrow_sum_split`).
- The `fail:` run (`cursorX = ..; cursorY = ..; return 0;`) copied over every pre-loop `goto fail` except the one
  ending its `else if` chain: 1965 -> 635 (`exit_tail_copy_all_but_one`); the copies add `cur` references, which put
  `cur` above `n` in global.c's order (`$s3`/`$s4`).
- Stores `(local.recs + n)->a = ..` and `(trackPointTable + i)->a = 4`: 635 -> 485 (`field_store_pointer_form`).
- The record array as its own local declared after the struct (`TrackCopy local; TrackPoint recs[200];`), read as
  `recs[n].x`: an `ARRAY_REF` of a declaration forces `$sp + 0x890` into a pseudo that loop.c hoists and reload
  spills (`lw $t7, 0xc8c($sp); addu $v0, $t7, $v0; lb $a0, 2($v0)`): 7412 -> 160 (`member_array_split`).
- The post-loop block lookup moved into the direction chain (`goto lk;` in three arms, `lk: next = ..;` in the last,
  `else { next = ..; }`), so the height test after the chain is a block of its own and combine keeps
  `lbu $s5; ..; andi $v1, $s5, 0xff`: 160 -> 50 (`chain_tail_label_copy`); the test written `T[cur].b != T[next].b`:
  50 -> 0 (`equality_load_swap`). Confirmed in the app: `compiler_experiments` EXACT, `suggest` saved, `matched`, 0.

Failed experiments that would otherwise be repeated:

- The record array kept in the struct: every read spelling (`&local.recs[n]`, `local.recs + n`, casts, comma) folds
  the member offset into the index at tree level (c-typeck's `&s.m` is `&s + offset`); an inline helper taking the
  array as a parameter reproduces the hoisted read but not the post-loop and final-loop reads.
- All three arrays as separate locals: the stores then use `$sp + 0x890` as their base (39022); only the record array
  is separate in the target.
- One `goto fail` copied at a time: 1965 or worse at every site.
- Per-arm lookups in the post-loop chain with the failure inline in every arm: jump2 inverts the first arm's `beq`
  before cross-jumping its lookup and merges the arm into the last one (1000); the `goto lk` form keeps the target's
  `beq ..., lk; j fail`.

What is controlled evidence and what is one function:

One function; each step was measured on the whole function with the app's judge and every family reproduces its step
from the source before it (decomp-repair `track_copy_repairs` 0.6.662, `chain_tail_repairs`). The fold, combine and
jump-order explanations were read from the 2.7.2 source and the pass dumps (`passes.py --save`), not from a controlled
grid.
