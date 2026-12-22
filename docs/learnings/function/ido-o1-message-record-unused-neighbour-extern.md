---
title: IDO -O1, a mailbox record's double store is missed when m2c also declares the unused second label
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 28-instruction N64 message poster, `void f(s32 arg0)`, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul`. It is a sibling of the one in ido-o1-mailbox-pair-defined-record.md: a halfword and a word fill a
message record, `osJamMesg` posts it, `osRecvMesg` waits. The target stores both members through one `lui $at`, the word
in the call's delay slot. The draft had the same lost label, `D_REC = 0; D_REC = arg0;`, but also declared the second
label, `extern s32 D_REC4;`, which nothing in the function uses.

The source change, and the measured result before and after (scores, the judge used):

`extern s16 D_REC;` became a record defined in the unit, `typedef struct { s16 type; s16 pad; s32 arg; } S_msg; S_msg
D_REC;`, with `D_REC.type = 0; D_REC.arg = arg0;`: **260 -> 0** in `fast_judge.py`, and byte-identical in the app. No
profile change. The `char sp20[8]; s32 pad[2];` frame was already in the saved best.

Failed experiments that would otherwise be repeated:

- The stores corrected on the two `extern` scalars (`D_REC = 0; D_REC4 = arg0;`): 310, a second `lui $at`.
- The record with both member stores, still `extern`: 310, the same extra `lui $at`.
- From earlier attempts' notes: the word stored first 370, `((s32 *) &D_REC)[1] = arg0` 570, a local pointer to the
  record 1436 (it grows the frame).
- `prove_chain.py --families all` on the saved best: none of 201 children improved. Two families are one guard away:
  - `overwritten_global_record_pair` declines when the neighbour's address is declared, even if the body never names it.
    With the unused `extern` deleted, its child is 0.
  - `tentative_global_run_struct` declines the 310 form because `&D_REC` is passed to a call.

What is controlled evidence and what is one function:

One function, verified by the app's judge; each spelling above marked with a score of 260, 310 or 0 was judged in
isolation. The JSON rule `shared_lui_message_record` covers both starting forms. It is on the repair list, not in the
library yet: no built `decomprepair` was new enough to run it. A Python stand-in for its regexes and guards gave a child
of 0 from both forms, and none when the target has a second `lui $at` between the stores. That `as1` shares `%hi` only
for a symbol defined in the unit stays a hypothesis (IDO's source is not public).
