---
title: A GBA state callback matches with bit-field flag writes and a copy of its argument
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---
What the function (or case) looked like and the exact compiler and flags:

A 200-instruction GBA object state function (`old_agbcc -mthumb-interwork -O2`): the argument is kept in two registers (one for the calls and one pointer member, a copy for the rest), and one flag byte gets four single-bit sets and clears. Saved best 770 after 87 automatic repair trials.

The source change, and the measured result before and after (scores, the judge used):

A typed rewrite: a struct record, `Obj *a = o;`, the four flag writes as bit-field members, `mC |= 1` / `mC &= 0xFE` on the sprite byte, and `static inline RandN`: 0 (app judge). From that source: the flag writes spelled as byte ops (`0x20 | *p`, `-0x21 & *p`) score 1660, without the copy 340.

Failed experiments that would otherwise be repeated:

`mC` bit 0 as a bit-field (`mC.b0 = 0`) loads 2 and negates where the target loads 0xFE (360). One bit-field site converted at a time barely moves the score (1660 -> 1630).

What is controlled evidence and what is one function:

One function; each ablation changed one thing in the matching source, judged by the app's judge-worker.
