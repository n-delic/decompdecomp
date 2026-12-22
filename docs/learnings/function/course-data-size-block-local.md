---
title: A size plus a constant added to a base is a block-local sum in each arm (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 92-instruction N64 course-data setter, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (its matched neighbours use
`-g`; without it the saved best scored 443). Two branch arms each compute a size from two table words and set a global
pointer past a base: target `subu v1; addiu v1, 0x400; addu v1, base, v1; sw v1`, a tail both arms share.

The source change, and the measured result before and after (scores, the judge used):

`v = end - start; G = base + (v + 0x400);` -> `{ s32 size = end - start + 0x400; G = base + size; }` in both arms:
15 -> 0 (the app's judge). One arm alone: 710 and 725, since cross-jumping no longer merges the tails. The saved best
also had a `(void)&base;` to remove. decomp-repair rules `void_address_fence_strip` then
`offset_sum_block_local_before_base` (#4552).

Failed experiments that would otherwise be repeated:

`v += 0x400; G = base + v;` in both arms 10 (another register); `v += 0x400; v += base;` 5 (operand order: GCC swaps a
commutative add whose target is its second operand); `base` as `u8 *` with `&base[v]` 10. `G = v = base + (v += 0x400);`
is 0 too but modifies `v` twice, so it is not faithful C.

What is controlled evidence and what is one function:

One function.
