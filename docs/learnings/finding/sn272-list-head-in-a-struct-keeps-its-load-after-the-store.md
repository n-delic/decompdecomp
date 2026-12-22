---
title: a list head global read after a store through a pointer stays there when the global is a struct member
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 480-byte N64 queue poster, SN GCC 2.7.2 build 0006 `-G0 -mips3 -mgp32 -mfp32 -O2`: it fills a record through a
global pointer (`sw` of kind, priority and `next = NULL` through `lw $v1, %lo(P)`), copies a payload per case, then
inserts the record into a priority list whose head is a plain global `Node *head`. The target loads `head`
(`lw $a1, %lo(head)($at)`) only after the record's stores; our build hoisted that load above them.

The source change, and the measured result before and after (scores, the judge used):

```c
extern Node *D_head;                 /* before: 480 */
typedef struct { Node *head; } List;
extern List D_head;                  /* after: every use D_head.head; 0 */
```

`fast_judge.py` under the profile above: 480 -> 0, accepted by the app (`suggest`, per-function profile). Declaring it
`extern Node *D_head[]` and reading `D_head[0]` also scores 0.

The rule: GCC 2.7's `true_dependence` treats a reference marked in-struct at a varying address (`p->next = ...`) and a
scalar at a fixed address as never aliasing. A plain scalar global is such a scalar, so sched is free to move its load
above the pointer stores; a member of a struct (or an array element) is in-struct too, the rule does not apply, and the
load keeps its place after the stores. When a target reads a plain-looking global after stores through a pointer it
could have been scheduled above, give the global a struct or array type. This is the SN 2.7.2 side of
`scalar-global-vs-array-element-store-order` (SN 2.8.1) and of `actor-struct-view-hoists-global-load` (KMC, the
opposite direction).

Failed experiments that would otherwise be repeated: reordering the record's stores, a local copy of the head read
first, and `volatile` on the record pointer all left 480 or worse.
