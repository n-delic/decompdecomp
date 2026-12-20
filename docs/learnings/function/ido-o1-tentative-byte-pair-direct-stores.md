---
title: IDO -O1, two adjacent byte globals stored through one lui $at are one tentative struct written directly
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-20
families: [tentative_global_pair_struct, tentative_global_pair_direct]
---

What the function (or case) looked like and the exact compiler and flags:

- An N64 puzzle game built with IDO 5.3, a 42-instruction display-list setter at `-O1` (stack homes for the two
  packet cursors, `lw` straight after each `sw`), profile `ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm
  -Wab,-r4300_mul`. It pushes two display-list commands, sets two adjacent byte globals (`0x8011FC50` and
  `0x8011FC51`) to 2 and 1, calls a render-mode setter and clears another byte.
- The m2c draft (saved best, score 160) had every instruction right except one: the target stores both bytes through
  one `lui $at` (`lui $at, %hi(D_8011FC50); ... sb $t9, %lo(D_8011FC50)($at); sb $t0, %lo(D_8011FC51)($at)`) and
  ours had a second `lui $at, %hi(D_8011FC51)` (2 reordered rows follow from it). The same function's two stores to the
  cursor global `D_800E20C0` already shared one `lui $at` in both, so `as1` reuses `$at` for one symbol and offset.

The source change, and the measured result before and after (scores, the judge used):

- `extern s8 D_8011FC50; extern s8 D_8011FC51;` replaced by a tentative (non-`extern`, uninitialised) two-byte struct
  definition, stored directly: `typedef struct { u8 a; u8 b; } S; S D_8011FC50;` and `D_8011FC50.a = 2;
  D_8011FC50.b = 1;`: **160 -> 0** in `fast_judge.py` and in the app's `compile_and_diff` (matched, linked bytes
  identical). The same with `s8` members (the library's spelling) is also 0.
- decomp-repair `tentative_global_pair_struct` already collapsed such a pair, but only through a function-local pointer
  (`S *p = &D; p->field_0 = ...`), the form an IDO 7.1 `-O2` function needed (ido-tentative-global-pair-lui-elision.md:
  there `uopt` CSEs an extern struct's address into a register). At `-O1` there is no `uopt`, and the pointer costs a
  frame slot and loads: `prove_chain.py --families tentative_global_pair_struct` found no improving child (160). The
  module now also offers the direct child as family `tentative_global_pair_direct`, which is the match.

Failed experiments that would otherwise be repeated:

- Both stores on one source line (as1 orders by line): 160, unchanged.
- `extern struct { u8 a; u8 b; } D_8011FC50;` written directly: 160 (the second `lui $at` stays: an `extern` symbol
  plus 1 is not known to share `%hi`).
- `extern u8 D_8011FC50[];` and `extern u8 D_8011FC50[2];` with `[0]`/`[1]`: 965 (ugen builds the address in a
  register, `lui; addiu; sb 0(rX)`).
- Tentative definitions of the two separate scalars (`s8 D_8011FC50; s8 D_8011FC51;`): 160.

What is controlled evidence and what is one function:

- One function, verified end to end in the app. The single-variable controls above (extern vs tentative, struct vs
  scalars vs array, pointer vs direct) were each judged with `fast_judge.py` from the same saved best.
- That `as1` shares `%hi` only for offsets of one symbol defined in the unit is a hypothesis from these probes (IDO's
  source is not available), consistent with the IDO 7.1 entry.
