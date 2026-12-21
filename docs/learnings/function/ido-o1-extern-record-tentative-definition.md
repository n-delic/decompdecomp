---
title: IDO 5.3 -O1, an extern record's two field stores share one lui only once the record is defined in the unit
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
families: [extern_record_tentative_definition]
---

What the function (or case) looked like and the exact compiler and flags:

- An N64 puzzle game built with IDO 5.3, a 28-instruction message poster at `-O1`, profile `ido-5.3 -O1 -mips1 -G 0
  -non_shared -Xcpluscomm -Wab,-r4300_mul`. It fills a two-field message record global (a halfword at +0, a word at
  +4), calls a lock helper, jams the message into a queue (`osJamMesg`), waits on a reply queue (`osRecvMesg`) and calls
  the unlock helper.
- The saved best (score 220) already typed the global as a record, `typedef struct { s16 unk0; s32 unk4; } Msg;`, but
  kept m2c's `extern Msg D_80128DC8;`. Every instruction was right but one: the target stores both fields through one
  `lui $at` (`sh $zero, %lo(D_80128DC8)($at)` and, in the call's delay slot, `sw $t6, %lo(D_80128DCC)($at)`), ours
  built a second `lui $at, %hi(D_80128DCC)` for the word field (4 reordered rows follow from it).

The source change, and the measured result before and after (scores, the judge used):

- `extern Msg D_80128DC8;` -> `Msg D_80128DC8;` (a tentative definition), nothing else: **220 -> 0** in `fast_judge.py`
  and in the app's `compile_and_diff`. The statement order of the two field stores does not matter here (both orders
  are 0): the word store goes into the call's delay slot either way.
- The function just before it in the file (matched, it posts the same record with `m0 = 1`) defines the record the same
  way, `typedef struct { s16 m0; s16 m2; s32 m4; } Dc8; Dc8 D_80128DC8;`; that spelling is also 0.
- `prove_chain.py --families all` on the saved best: no child of 66 improved on 220. `tentative_global_pair_struct`
  covers two scalar `extern`s that should be one record, not a record that is already one but still `extern`. The new
  decomp-repair family `extern_record_tentative_definition` drops `extern` from a complete record global whose fields
  the function stores (at least two fields touched, one stored).

Failed experiments that would otherwise be repeated:

- None were needed here; ido-o1-tentative-byte-pair-direct-stores.md has the controls for the scalar-pair shape (an
  `extern struct` keeps two `lui $at`, an `extern` array builds the address in a register).

What is controlled evidence and what is one function:

- One function, verified in the app; the single edit (only `extern` removed) was judged in isolation from the saved
  best. That `as1` shares `%hi` only for offsets of one symbol defined in the unit is a hypothesis drawn from this and
  the earlier byte-pair probes (IDO's source is not available).
