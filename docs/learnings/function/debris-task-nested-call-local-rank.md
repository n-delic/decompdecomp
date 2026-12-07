---
title: debris task nested call local rank
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 322-instruction N64 task loop (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`) that spawns three debris
pieces per wave into three 5-slot arrays and then, per slot, frees finished pieces and tests the first against four
linked actors. The project filed only its first 60 instructions as the function, so the machine draft stopped there
(27998); m2c's full draft under the same profile scored 13325.

The source change, and the measured result before and after (scores, the judge used):

All scores from `fast_judge.py`, confirmed with `compile_and_diff`.
- Plain C from the target (13325 -> 3795): typed records for the task state (`a[5]`, `b[5]`, `c[5]`, count, timer)
  and the debris (node at 4, a 0x18-byte transform at 0x68 copied as one struct: GCC's 4+2-register block move),
  `(u8 *)node + 0x14` where m2c had scaled `M2C_UNK *` arithmetic (+0x50), `if/else if/else continue` arms, a `break`
  out of the actor loop, the vector copy for the effect as a 12-byte struct.
- The track flag as a struct member (`track->flags = 1`) instead of `*track = 1`: the store sinks into the
  `getTableItem` delay slot (3795 -> 3375; the library's `deref_member_store` finds it).
- One scratch handle `h` for all three arms, and the nested `clearLinkTagBit(getDebrisHandle(a->node->handle, 0))`
  of the first arm written as `h = getDebrisHandle(...); clearLinkTagBit(h);` (3375 -> 0). No instruction changes:
  the extra weighted set and use lift `h` (27 -> 33 refs, `floor_log2` 4 -> 5) above the actor loop's induction
  pointer (3.75), so `h` takes `$s0`, the pointer `$s1` and the counter `$s2`, as in the target. decomp-repair
  `nested_call_local_name`. The same edit on the hit arm's `clearLinkTagBit` also gives 0.

Failed experiments that would otherwise be repeated:

- A handle local per arm: 3585 (worse); only the first arm's own local: 2765 with the init loop counted by `j`.
- `j = 0` before the flag test: spills `alive` (frame 0x58).
- A user pointer for the actor table (`actors = gLinkedActors`, stepped or indexed): identical code.
- The outer `for (;;)` as a goto loop: 3645; the actor loop as a goto loop: 4520.
- prove_chain `--families all` (800 judged) from 2765: nothing.

What is controlled evidence and what is one function:

One function. The allocator rule (`floor_log2(refs) * refs / live`, refs weighted by loop depth) is GCC 2.7.2's
`global.c`/`flow.c`; that naming a nested result through a dead scratch local adds refs without code is read from
this function's dumps (`passes.py`).
