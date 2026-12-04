---
title: a second GBA stack-buffer frame match, an address-only scalar that is a 256-byte object
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags: a 48-instruction Thumb screen setup of a
GBA game (`old_agbcc -mthumb-interwork -O2`) with one stack object, passed by address to an initialiser first and to
a release call last. m2c declared it `M2C_UNK sp0;`. No call passes the object's length.

The source change, and the measured result before and after (scores, the judge used): `u8 sp0[0x100];`, the size of
the prologue's frame, and `&sp0` written `sp0`. Saved best 2 -> 0 in the app's judge, recorded as matched.

The library: decomp-repair `arm_frame_stack_object` (merged while this match was being worked) writes this exact
source as its first child from the saved score-2 draft, judged 0 by the app's judge-worker. So the room rule alone
(frame end minus `spXX`) is enough when no call names a length.

Failed experiments that would otherwise be repeated: `stack_local_size_adjust` (15 to 17 words, +-8/16 bytes) and the
app's 476 automatic reuse and repair trials did not close it before that family existed. A second family written in
parallel for the same frame rule (decomp-repair #2538) was closed as a duplicate: check the library's open pull
requests and fetch main before writing a frame family.

What is controlled evidence and what is one function: the family run on the saved draft is controlled; the match is
one function.
