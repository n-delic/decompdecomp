---
title: two inline out-parameter getters spill both values, one unread
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

An N64 grid constructor. After a wait loop the target reads two neighbouring halfwords through two loads of the same
pointer member, sign-extends both and stores each to its own word slot in the frame; only one is read again.

The source change, and the measured result before and after (scores, the judge used):

`static inline void gw(T *t, s32 *v) { *v = t->w; }` and its twin for the height, called on two scalar locals
(`gw(o->b, &w); gh(o->b, &h);`): 0, the exact judge.

Failed experiments that would otherwise be repeated:

One struct local filled by a setter: 365. Two scalar locals filled by one getter with two out-parameters: 105.

What is controlled evidence and what is one function:

One function; the repair is a request on the machine's list, no rule expresses it.
