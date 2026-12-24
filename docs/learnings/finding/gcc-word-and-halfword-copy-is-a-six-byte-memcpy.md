---
title: gcc word and halfword copy is a six byte memcpy
kind: finding
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-24
---

What the function (or case) looked like and the exact compiler and flags: a 56-instruction table refresh routine
(the flags above). Per flagged entry the target copies a word and the halfword after it with both loads first:
`lw $t0, 0(src); lh $t1, 4(src); sw $t0, 0(dst); sh $t1, 4(dst)`. Two C stores, `*(s32 *)d = *(s32 *)s;
*(s16 *)(d + 4) = *(s16 *)(s + 4);`, load and store one at a time (saved best 245).

The source change, and the measured result before and after (scores, the judge used): one six byte block copy,
`memcpy(&D[i], &entries[i], 6)`, with both pointers of a word aligned record type: 0 in the app's judge in a
typed rewrite. From the saved best: the call with the addresses written in it through
`(s32 *)(s32)` casts 30, then the reload of the address inline (`reload_temp_inline`) 0. decomp-repair rule
`word_half_member_block_copy` does the first step.

Failed experiments that would otherwise be repeated: the same call on the draft's `u8 *` locals, also cast to
`(s32 *)` or to a struct pointer, scores 1260: GCC keeps the byte alignment and writes `lwl`/`lwr`/`lb`. A record
assignment `*(T *)d = *(T *)s` with `T { s32 a; s16 b; }` copies eight bytes, not six (not tried here: its size
is 8 by the ABI). Member by member through a typed record: 1420.

What is controlled evidence and what is one function: one function, one compiler; the scores are the app's
standalone judge.
