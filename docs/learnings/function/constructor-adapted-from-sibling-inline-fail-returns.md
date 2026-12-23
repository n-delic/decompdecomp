---
title: A constructor adapted from a matched sibling, with each failure return written inline
kind: function
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 155-instruction N64 vehicle-part
constructor (allocate a record, clear its fields, load one or three named models per kind, set the object's state),
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`, a per-function profile like its matched neighbours. The saved best was an m2c-shaped
draft at 5066 (3710 under `-g`).

The source change, and the measured result before and after (scores, the judge used): writing it from a matched sibling
constructor (same records, same load/switch/state shape; only offsets, symbols, calls and one missing switch case
differ) was 530 on the first compile. It had one `fail: obj->state = 0; return;` label reached by two `goto fail`. With
`obj->state = 0; return;` written at each of the three places it was exact (app judge, 0). jump2 cross-jumps the copies
into the one block the target has. The library family `one_goto_run_copy` makes that step (530 -> 0).

Failed experiments that would otherwise be repeated: moving the `fail:` label into the other block gave 536 (the
constant 1 then sits in an extra saved register, `$s6`); `switch` without the `(u32)` cast, a cast on the compared 1
and an `else { goto fail; }` form all stayed at 536.

What is controlled evidence and what is one function: one function. The register effect of the shared label is observed,
not confirmed in the compiler source.
