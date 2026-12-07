---
title: stack slot widened to frame room
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags: a 59-instruction N64 resource loader built
with gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. One pointer local `void *sp10;` is filled through `&sp10` by a
callee in a loop and also assigned as a value. The target's frame is 0x40 (locals 0x10..0x1f); the draft's is 0x38.

The source change, and the measured result before and after (scores, the judge used): `void *sp10;` became
`void *sp10[4];`, `&sp10` became `sp10` and the value use `sp10[0]`. Judge score 93 -> 75 (only register differences
left), then exact after caching the loaded count in a local and splitting `t = f() + 4;` into `t = f(); t += 4;`.
An unused `s32 pad[2];` beside the scalar left the slot at 0x18 in either declaration order: an unused scalar takes no
frame, and the array slot is what moves the local to 0x10. The library's `stack_object_extent` never fired (non-byte
local with value uses, and `void *sp10;` has no space before the name); `stack_object_value_extent` (decomp-repair
#2661) covers it.

Failed experiments that would otherwise be repeated: declaration-order permutations of the locals (no effect on
registers); `pad[2]`/`pad[3]` arrays (stack offset of the slot wrong).

What is controlled evidence and what is one function: one function; the frame arithmetic is general.
