---
title: IDO -O1, one lui $at then two constants then two byte stores is a two-byte record defined in the unit, its second member stored first
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
families: [tentative_global_pair_direct, allocation_lever]
---

What the function (or case) looked like and the exact compiler and flags:

- An N64 puzzle game built with IDO 5.3, a 49-instruction initialiser of nothing but global stores, at `-O1`, profile
  `ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (unchanged). It starts

      lui $at, %hi(G1); addiu $t6, $zero, 0xFE; addiu $t7, $zero, 0xFF; sb $t6, %lo(G1)($at); sb $t7, %lo(G)($at)

  with `G1` = `G + 1`, and every later store has a `lui $at` of its own. The saved best (515) was right but for these
  five instructions. Both constants ahead of both stores looks like temporaries; it is only `as1` scheduling the
  second `addiu` up once no second `lui $at` stands between the stores.

The source change, and the measured result before and after (scores, the judge used):

- `extern u8 G; extern u8 G1;` became a record defined in the unit, `typedef struct { u8 a; u8 b; } BytePair;
  BytePair G;`, stored directly: **515 -> 190**. The five rows left are operands only: the constants and the two
  symbols the other way round.
- The two stores exchanged, `G.b = 0xFE; G.a = 0xFF;` (the `lui`'s own symbol names the member stored first):
  **190 -> 0**, in `fast_judge.py` and in the app's `compile_and_diff`.
- decomp-repair main reaches it from the saved best in those two steps, each an improvement:
  `tentative_global_pair_direct` (#3739) 190, then `allocation_lever`'s statement exchange 0. The app's pin (0.6.716)
  is older than the first family, which is why nothing had offered it. No new repair was needed.

Failed experiments that would otherwise be repeated:

- The exchange without the record: 520. On its own it is worse, so earlier sessions dropped it.
- The record as an `extern`, second member first: 520 (each member keeps a `lui $at`).
- The two scalars defined in the unit without a record: 515, and 520 exchanged.
- From the function's notes (earlier sessions, not repeated here): `u8` locals for the constants 1490-1550, `register`
  ones 855, a pointer to the pair 745-1645, `[1]`/`[0]` on an array 1185, `-O2` 760, `-O3` 3735.

What is controlled evidence and what is one function:

- One function, verified in the app. The record, `extern` and order controls were each judged from the same saved best.
- The rule (`as1` shares `%hi` only between members of one symbol defined in the unit) is the one of
  `ido-o1-tentative-byte-pair-direct-stores.md` and `../finding/ido-initialised-object-lui-per-sixteen-bytes.md`; this
  is a second case of it, inferred from probes since IDO's source is not public.
