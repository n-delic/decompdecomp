---
title: A struct member store that sched moves below a plain global's load stays ahead written through its address
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 331-instruction N64 menu transition (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`) fills a task record returned by a
call: `b = *(Banner **)(task + 0x24); b->owner = arg0; b->count = n; b->index = i; b->sel = gMenuSelected;`. The target
stores `owner` (`sw $s1, 0($v0)`) before `lui/lw gMenuSelected`; every candidate loaded the global first.

sched.c's `true_dependence` (2.7.2, lines ~830-880) says a MEM_IN_STRUCT_P reference through a varying address never
conflicts with a non-struct reference at a fixed address, so a member store (`b->owner`) and a scalar global load are free
to swap, and the scheduler hoists the load. A store spelled through its address (`*&b->owner = arg0;`, or
`*(void **)b = arg0;`) is an INDIRECT_REF of a non-aggregate type, not MEM_IN_STRUCT_P: it conflicts with the load and
stays ahead of it.

The source change, and the measured result before and after (scores, the judge used):

`b->owner = arg0;` -> `*&b->owner = arg0;` (or `*(void **)b = arg0;`): 60 -> 0 (fast_judge, the app's judge-worker;
confirmed by compile_and_diff, the function recorded matched). decomp-repair family `member_store_plain_deref` offers it.
The reverse (a cast store that should move after the global read, written as a member) is `member_store_global_load`.

Failed experiments that would otherwise be repeated:

All 24 orders of the four member stores: best 60 (owner first), the load stayed above the owner store in every one.
`b->sel = *&gMenuSelected;` (the load side through its address): 60, a fixed address is still a fixed address.

What is controlled evidence and what is one function:

One function; the rule is read from the compiler source, and the earlier steps of the same match (a plain rewrite from
the target: a `switch` per flag kind, each loop its own `for`, separate locals per flags read, `id = (u16)(gMenuSelected +
0x101)` read before `gMenuCursor->m158 |= 0x300`) took the m2c best from 6004 to 60.
