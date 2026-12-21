---
title: IDO -O1, a mixed-width run of globals sharing one lui $at is a defined struct, and scalars passed by address are one frame record
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
families: [tentative_global_run_struct, addressed_frame_record, tentative_global_pair_direct]
---

What the function (or case) looked like and the exact compiler and flags:

- An N64 puzzle game built with IDO 5.3, a 236-instruction initialiser at `-O1` (every global reloaded after its
  store, `lui; lw` per use), profile `ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. It sets up an
  audio heap, fills a configuration block on the stack for one call (`f(&sp5C, 0xC, &sp50)`), clears three adjacent
  flag globals (`s16` at `0x80121FF0`, `s16` at `+2`, `u8` at `+4`) and loops until the byte is set.
- The saved best scored 201: two rows were an extra `lui $at, %hi(D_80121FF2)` and `lui $at, %hi(D_80121FF4)` (the
  target stores `sh $zero; sh $zero; sb $zero` through one `lui $at`), and one row the byte member of the stack block
  (`sb $t5, 0x78($sp)` in the target, `0x6b($sp)` in ours: m2c's `s8 sp78` got its own byte home).

The source change, and the measured result before and after (scores, the judge used):

1. The three `extern` scalars as one tentative struct defined in the unit, written directly:
   `typedef struct { s16 unk0; s16 unk2; u8 unk4; } S_80121FF0; S_80121FF0 D_80121FF0;` and
   `D_80121FF0.unk0 = 0; D_80121FF0.unk2 = 0; D_80121FF0.unk4 = 0;` (the loop reads `D_80121FF0.unk4`): **201 -> 1**
   in `fast_judge.py`. The judge links the tentative definition at the symbol's address (the unit's `.bss` is 16 bytes).
2. m2c's scalars `sp5C`, `sp60`, `sp64`, `sp6C`, `sp70`, `sp74`, `s8 sp78` as one record local with members at their
   offsets and one trailing word (`s32 unk20`, 0x24 bytes), declared where the first scalar was, the search's unused
   `char pad[8]` dropped, and the call as `f(&sp5C.unk0, ...)`: **1 -> 0** in `fast_judge.py`, and the app's
   `compile_and_diff` recorded the match (linked bytes identical). The `sp50`..`sp58` block stayed scalars.

decomp-repair had neither step: `prove_chain.py --families all` judged 400 of 1036 children of the saved best with no
improvement, and all 1040 children of step 1's result (`--max-judged 0`) with none. `tentative_global_pair_struct`
takes exactly two globals of one type. The steps are now `tentative_global_run_struct` (runs of three or more, or of
mixed widths, laid out as C lays out a struct) and `addressed_frame_record` (an address-taken `spXX` and the scalars
above it up to the next address-taken one, with and without a tail word and an unused frame pad).

Failed experiments that would otherwise be repeated:

- An `extern` struct for the three flags, written directly (all three stores on one line too): 201, unchanged.
- The record without the trailing word (0x20 bytes): 16 (the frame `0x78`, every slot 4 low).
- The record with the tail word but `char pad[8]` kept above it: 2. Without the tail and with the pad kept, before or
  after the other locals: 14.
- Both blocks as records (`sp50` too) with `temp_t4` dropped: 16.

What is controlled evidence and what is one function:

- One function, verified end to end in the app; each control above was judged with `fast_judge.py` from the same
  state (step 1's result for the frame controls).
- IDO 5.3 `-O1` probes with `compile_snippet.py`: three stores to members of an `extern` struct, through a
  `register` pointer or chained, each keep a `lui` per store (or build the address in `$a0`); the same struct defined
  in the unit (tentative or `static`) shares one `lui $at`. That `as1` shares `%hi` only for a symbol defined in the
  unit remains a hypothesis (IDO's source is not available), consistent with ido-o1-tentative-byte-pair-direct-stores.md.
- Why the record needed a tail word is not known: the function never reads it; it may be a member the callee reads.
