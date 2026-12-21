---
title: IDO -O1: one record element past a pad, written for the assignment and the guard reads together
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 391-instruction N64 score-table printer, `void f(s32 *arg0, f32 arg1)`, IDO 5.3 `-O1 -mips1 -G 0 -non_shared
-Xcpluscomm -Wab,-r4300_mul` (no uopt: every variable lives in its stack home). Its first loop walks five 0x18-byte
entries that start 0xFFC bytes into the object a global byte pointer `D` points to. The target computes the element
address once and keeps it for the pointer local and both guard reads, with the global's load in the lower temporary:

```
lw    $t3, 0x3C($sp)        ; i
lui   $t2, %hi(D)
sll   $t4, $t3, 2 ...       ; i * 0x18
lw    $t2, %lo(D)($t2)
addu  $t5, $t2, $t4         ; D + i * 0x18
addiu $t6, $t5, 0xFFC
sw    $t6, 0x44($sp)        ; p = ...
lw    $t7, 0x1008($t5)      ; guard 1
lw    $t8, 0x100C($t5)      ; guard 2
```

Rule (hypothesis from IDO's output; IDO has no source): ugen evaluates a byte sum `D + i * 0x18 + 0xFFC` with the
product first (it takes the lower temporary), but an array element of a record, `&((R *)D)->e[i]`, with its base
first; the pad inside the record lets the constant offsets fold into each load's displacement while the base-plus-index
sum is shared across the block.

The source change, and the measured result before and after (scores, the judge used):

m2c's byte form (`p = D + i * 0x18 + 0xFFC; if (*(s32 *)(D + i * 0x18 + 0x1008) != 0 && *(s32 *)(D + i * 0x18 +
0x100C) != 0)`) scored 270 with only the `$t2`/`$t3`/`$t4` rows of that block swapped. The saved best (214) had
reached the target's register order with two search temporaries (`__repair_operand = D; temp = i * 0x18;`) whose
stack homes moved the counter and added two frame slots. Every sum of the group written through one record element
(fast_judge and the app's `compile_and_diff`, 270 -> 0):

```c
typedef struct { u8 b[24]; } U8Bytes24;
typedef struct { u8 pad[0xFFC]; U8Bytes24 e[1]; } U8Bytes24At0xFFC;
    p = ((U8Bytes24At0xFFC *) D)->e[i].b;
    if ((*(s32 *)(((U8Bytes24At0xFFC *) D)->e[i].b + 0xC) != 0) && (*(s32 *)(((U8Bytes24At0xFFC *) D)->e[i].b + 0x10) != 0)) {
```

`(u8 *)&((R *)D)->e[i]` and a named-member struct (`Entry`, `Big` with `entries[5]`) match the same way. decomp-repair
`byte_offset_record_element` offers the whole group as one child.

Failed experiments that would otherwise be repeated:

The assignment alone written as the element: 1255. The guard reads alone: 1365. A record array cast off the offset
base, `((Entry *)(D + 0xFFC))[i]`, for all three sites: 1180 (the pad must be inside the record the base points to).
Earlier agents: declaration orders, `char sp48[0x48]`/`[0x50]`, loop-weight wrappers and a separate counter (214 to
619); `prove_chain.py --families all` from the byte form found only `allocation_lever` (267).

What is controlled evidence and what is one function:

One function, verified by the app's judge. The subset scores are controlled (each site changed back from the exact
source on the same compiler). The operand-order rule is inferred from the output, not from compiler source.
