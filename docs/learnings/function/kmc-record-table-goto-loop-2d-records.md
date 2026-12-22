---
title: A goto loop over a stepped byte offset plus a global row term is a 2-D record array in a real loop (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: symbol_constant_store_target_width
---

What the function (or case) looked like and the exact compiler and flags:

A 41-instruction N64 record-table release loop, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (the function's own profile).
For eight records in the row a global selects, if a record's word at +0 is set, pass its halfword at +4 to a release call
and store -1 there. m2c wrote a backward `goto` loop with a byte offset `var_s0 += 0x14`, a counter `var_s1`, and every
access as `*(T *)((u8 *)D_X + var_s0 + G * 0xA0)` over two symbols four bytes apart (`D_X`, `D_X + 4`), the last store
`*(s32 *)` where the target has `sh`. The target holds the -1 in `$s2` (hoisted, frame 0x20) and addresses every access
`lui $at/$aN; addu; op %lo(D)` inside the loop.

The source change, and the measured result before and after (scores, the judge used):

Scores from `fast_judge.py` (the app's judge), confirmed in the app (byte-identical):
- saved best 637; the last store as `*(s16 *)` 442 (decomp-repair rule `symbol_constant_store_target_width`).
- `typedef struct { s32 active; s16 id; s16 pad; s32 rest[3]; } Rec; extern Rec D_X[][8];` with
  `for (i = 0; i < 8; i++) { if (D_X[G][i].active != 0) { f(D_X[G][i].id); D_X[G][i].id = -1; } }`: 0.
  The same in a `do { } while (i < 8)`: 0. Record size is the byte step (0x14), the column count the row multiplier over
  it (0xA0 / 0x14 = 8); the second symbol is a member (ROM mode compares linked bytes, so the relocation's name is free).

Failed experiments that would otherwise be repeated:

- goto loop to `do { } while` with the raw byte sums: 924-934. The -1 is hoisted then, but so is `D_X + 4`'s address
  (into `$s3`, frame 0x28).
- `for` loop with raw sums `D + G * 0xA0 + i * 0x14`: 1864-1869.
- the 2-D records with the `goto` kept: 1115 (a goto loop has no loop notes, so loop.c never hoists the -1).
- flat `((Rec *) D)[G * 8 + i]`: 2825.
- a `s16 none = -1;` local before the goto loop: 275 (scaffolding; not used).
Only the record subscript and a real loop together give both the hoisted constant and the unhoisted address.

What is controlled evidence and what is one function:

One function. The store-width rule was checked on it (child = the hand edit, 442) and on C without the shape (no child).
The loop rewrite is on the repair list (1797917778-96f3), composing requests 2d24 and 94c9.
