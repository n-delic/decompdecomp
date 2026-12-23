---
title: a guarded arm that shares a later arm's tail keeps its own compare only as early returns (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

An 80-instruction voice allocator: an `if`/`else if` chain whose arms each release a slot, fill it and `return 1`,
with one `return 0` at the end. The first arm and the last one run the same `sltu` priority compare, release and call.
In the target the first arm has its own compare ending `beqz` to the last arm's `jal releaseSoundSlot`, then
`j` to the failure tail; the last arm's compare ends `bnez` to that tail.

- First arm as `if (!(flags & 1) && priority >= slot->priority) { release; fill; unlock; return 1; }` falling to the
  shared `return 0`: cross-jumping merges its compare with the last arm's too (610 under `-g`).
- First arm as `if (flags & 1) { unlock; return 0; } if (priority < slot->priority) { unlock; return 0; } release; ...
  return 1;`: exact. `if (flags & 1) { } else if (priority < slot->priority) { } else { release; ... }` is exact too.
- One `slot` local with the call and `return 1` once after the chain: 760.

The saved draft also read through a stack word as `(s8 *) sp28 + 0x20` (the array's address, not the pointer it
holds) and called the release with no argument. decomp-repair rules `stack_word_read_past_array_deref` and
`call_argument_from_following_copy` (#4743) fix both; then `goto_call_tail_copy` and `observed_stack_array_record`
reach 0.
