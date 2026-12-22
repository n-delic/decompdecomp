---
title: An initialiser's wrapping index is a post-increment and a wrap `if` (KMC GCC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: observation
date: 2026-12-22
---

An N64 emitter initialiser (80 instructions): a two-pass load loop, then twelve records of 0xB0 bytes set up with an
index that alternates between two loaded models (`sltiu; negu; and` on the index). Flags: `-G0 -mips3 -mgp32
-mfp32 -O2 -g`, the profile of its matched neighbours (the saved best scored 960 at -O2, 630 with `-g`).

Matching source: records typed and read by subscript in plain `for` loops, then

    setup(&emitters[i], models[j++]);
    emitters[i].flags |= 0x8200;
    if (j >= 2) { j = 0; }

Measured with the app's judge: the typed loops with m2c's `t = j + 1; ...; j = t < 2 ? t : 0;` scored 335; the
spelling above 0 (decomp-repair rule `wrap_ternary_postinc_index`). The wrap `if` before the flag update scored 60.
Stepped byte cursors in the second loop with only the wrap fixed scored 740: that half is the queued
cursor-walk-to-typed-records repair. One function; no controlled test.
