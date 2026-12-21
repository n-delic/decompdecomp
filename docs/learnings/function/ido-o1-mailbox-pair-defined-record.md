---
title: IDO -O1: m2c's double store to one global is a mailbox record defined in the unit
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 28-instruction N64 message sender, `void f(void *arg0)`, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul`. It tests a word of its argument, fills a two-member mailbox record (a halfword command and a word
argument) and jams it into a queue with `osJamMesg`, then waits on `osRecvMesg`. The target writes the record through
one `lui $at`:

```
lui   $at, %hi(D_REC)
...
sh    $t8, %lo(D_REC)($at)
sw    $t6, %lo(D_REC+4)($at)     (shown as the label of the word, D_REC+4)
```

m2c's draft named both stores after the record's first member, so the C stored twice to one address:
`extern s16 D_REC; ... D_REC = 1; D_REC = arg0;` (score 205: an `sh` where the target has the `sw`, and the second
store missing).

The source change, and the measured result before and after (scores, the judge used):

1. The record as the game declared it, with a member store each: `typedef struct { s16 m0; s16 m2; s32 m4; } Rec;`,
   `D_REC.m0 = 1; D_REC.m4 = (s32) arg0;`. Declared `extern Rec D_REC;` it scored 320: every store right, but a
   second `lui $at, %hi(D_REC+4)` before the `sw`.
2. The same record **defined in the unit** (`Rec D_REC;`, a tentative definition): 0, byte-identical in the app's
   judge (`compile_and_diff`, the app's judge-worker gave 0 first). A matched sibling in the same file declares its
   own mailbox record the same way.

Neither the prototype's `s16 *` parameter for `&D_REC` nor the `(s32)` cast on the pointer changed a byte (IDO only
warns about the pointer types).

Failed experiments that would otherwise be repeated:

- The `extern` record (320): IDO keeps the `%hi` of an `extern` symbol per access, so the word member gets its own
  `lui $at`. That `as1` shares `%hi` across members only for a symbol defined in the unit is a hypothesis drawn from
  these probes and from `tentative_global_pair_direct`'s two byte externs (IDO's source is not public).
- No library family reached it: `prove_chain.py --families all` judged all 196 children of the saved best and none
  improved on 205. `tentative_global_pair_direct` needs two declared neighbours and declines when `&G` is taken;
  here the second address never reached the source at all.

What is controlled evidence and what is one function:

One function, verified by the app's judge. decomp-repair `overwritten_global_record_pair` (Rust only) reads the
target's `%lo` stores to find the second member's offset and width, and offers the defined record with member stores
as one child; from the saved best that child is the match.
