---
title: agbcc: a member read twice goes through one local, and a handle then stays in r0
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An 88-instruction GBA list walk that unlinks entries: a node's `u8` member picks an object, a call returns a
handle, and the member is read again to store it through the resolved handle (`ldrh r0, [r0]; adds r0, r0, r1;
ldrb r1, [r4]; strb r1, [r0, #2]`). With `node->obj` written at both places the byte temporary takes r0, the
handle moves to r1 and an extra `adds r1, r0, #0` appears.

The source change, and the measured result before and after (scores, the judge used):

One `u32 n` at function scope, assigned before each use (`n = node->obj; obj = &objs[n]; ... n = node->obj;
h[2] = n;`): 385 -> 20 (app's judge-worker). Then the resolve in a `static inline` that makes the call and keeps
the handle in a `u32` (`r = (u32)h; if (r != 0) { r = *(u16 *)r; if (r & 0x10000) r = 0; r += base; }`): 45,
and the library's `local_weight_ladder`: 0. Also: `list[--count] = i` as one expression, not a decrement and a
store (4240 -> 425; written apart, the count's address is hoisted out of the loop).

Failed experiments that would otherwise be repeated:

Inline resolves taking the call's result as an argument, `?:` forms, a result pointer of its own, and every
family of prove_chain on the 385 source (no child of 319 improved, merges included).

What is controlled evidence and what is one function:

One function.
