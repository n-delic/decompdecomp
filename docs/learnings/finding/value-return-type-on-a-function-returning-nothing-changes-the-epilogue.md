---
title: a value return type on a function returning nothing changes the epilogue under -g
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 205-instruction N64 vehicle sound updater (an `if (mode == 1) { .. } else { .. }` whose arms end in flag tests,
no `return` anywhere) had a saved best declared `short f(void *)`. The function returns nothing.

Measured with the app's judge, `short` against `void`, the rest unchanged:

| return type | -O2 | -O2 -g |
|---|---|---|
| `short` | 120 (saved best) | 100 |
| `void` | 160 | 0 |

Neither change pays alone. Under `-g` the value return type left one extra `nop` in a branch delay slot; on a sibling
function the same day it was the epilogue's `jr $ra` / `addiu $sp` order, and `s32` and `volatile s32` stayed at the
same score as `short`. The matched siblings in the same address stretch are built with `-g`.

decomp-repair's `valueless_return_void` rule writes `void`. It only helps where the `-g` profile is judged too.

One function measured here, one reported by another session; why cc1 keeps the separate return path was not read
in the compiler's source.
