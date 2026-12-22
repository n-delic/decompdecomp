---
title: a free-list split whose store address is computed before the masked size load
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A small N64 heap allocator, SN GCC 2.7.2 build 0006 `-G0 -mips3 -mgp32 -mfp32 -O2`: after choosing the best free
block it splits it, writing the remainder's header at `best + size + 4` when the block's masked size
(`*best & 0x7FFFFFFF`) differs from the request. The target computes `addu $a1, $a0, $v1` (the remainder's address)
before `lw; and` reads the size; m2c's `*(u32 *)((u8 *)best + len) = avail - len;` computed it after, at the store.

The source change, and the measured result before and after (scores, the judge used):

```c
len = size + 4;
q = (u32 *)((u8 *)best + len);     /* new: the address in a local, before the load */
avail = *best & 0x7FFFFFFF;
if (avail != len) *q = avail - len;
```

`fast_judge.py` under the profile above: 70 -> 0, accepted by the app with a per-function profile. When the target
forms a store's address before an unrelated load it could have waited for, give the address its own local assigned
there (likely: the pseudo is set before the load, and sched does not sink it past it; not isolated).
