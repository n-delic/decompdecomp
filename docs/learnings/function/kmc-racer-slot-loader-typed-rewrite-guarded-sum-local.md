---
title: a racer-slot loader written typed from the target, then a guarded store's sum computed before the if (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 429-instruction N64 racer-slot loader, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the function's own profile). Two
arms on a byte flag: one fills 21 seven-byte racer records and eight 12-byte load entries; the other loops over 21 racers,
picks each racer's slot (from a colour table, or a random pick retried until it differs from the earlier racers'), then
steps the slot `% 21` until the pool has room. The saved best was m2c's raw draft at 18556, every earlier agent tuning it.
The target shows `-O2` strength reduction plainly: five reduced givs (`i * 7` twice as an offset and as `&e[i].b1`,
`&e[i]`, `i * 0x8B4`, `i * 0x18`), the last two and the `% 21` multiplier spilled to stack homes.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge (`fast_judge.py`), each step confirmed with `compile_and_diff`; the last was byte-identical.
1. Written once from the target, typed (records for the 12-byte load entries and slots, `Rec7` racer records, `for` loops,
   gotos only for the two shared tails `load:` / `assign:`): 18556 -> 3463 at the first compile.
2. The colour table as a pointer to a two-dimensional table (`ColorSet *p; p[mode][i]`, which gives the `i * 0x18` giv and
   its stack home), and the ring stepper's matched `s32` return (signatures.py): 1575.
3. `gLoadValues[i]` at every site in place of a pointer stepped in both arms: 395. The target sets that register among the
   giv starts after the hoisted constants, so it was a giv, not a user pointer.
4. `count++` after `acquireSlot(..)` instead of before it: 385.
5. The table as a pointer to a record whose member is the table, `p->rows[mode][i].b[0x47]`: 370. The target adds the
   two index terms first and the base last (`addu $v0, $t0, $v0; addu $a0, $a0, $v0`); `p[m][i]` adds `p + m * 0xC0` first.
6. The duplicate check compares the element just stored, `A[i].b1 == A[j].b1`, not the local that was stored to it: 100
   (the other operand order 105). cse reuses the stored `$v0` (`sb $v0; andi $a0, $v0, 0xff`); the local cost a `move`.
7. `w = v + 21;` before `if (gRacerPaletteDisabled == 0) { e->b2 = v; e->b3 = w; }`, not `e->b3 = v + 21` in the arm: 0.
   The target computes the sum in the guard's delay slot and loads `v` before the guard's global; `w` as `u8` or `s32` alike.
   decomp-repair rule `guarded_sum_local_before_if` (#4885) offers it, judged 0 from step 6's source.

Failed experiments that would otherwise be repeated:

- Byte-offset spellings of the table read, `((u8 *) p)[i * 0x18 + mode * 0xC0 + 0x47]` and its casts: 1137-1142 (the
  `i * 0x18` giv becomes `(2i + i) << 3`); `(*p)[mode * 8 + i]`: 1513-1523.
- Spelling the stepper's result local as `s32`, `u32`, `s8` or a chained `e->b1 = v = f(..)`: all 370 or 395; only dropping
  the local for the stored element (step 6) moved it.
- The local for step 7 typed `s32`/`u32`/`s8`, or the sum written `0x15`: 100; only a second local set before the guard helps.
- `count++` before the bank store: no change (395).
- Library chains from step 6's source with `--families all` stop at the 400 cap with one `volatile` child (90); no family
  offered step 7 before the rule. Steps 5 and 6 have no family: repair requests 1798024286-55be and 1798024286-4699.

What is controlled evidence and what is one function:

One function. Step 7 is also checked as a rule on a source without the shape (no child) and on a test whose arm reassigns
the local (no child). The giv reading in step 3 and the get_inner_reference reading in step 5 are hypotheses from the code
shape, not traced in the compiler's dumps.
