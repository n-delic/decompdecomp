---
title: race slot byte copy cse head
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 276-instruction N64 race-slot setup function (SN GCC 2.7.2, `-G0 -mips3 -O1 -mgas -meb -mhard-float`, no
scheduling, no strength reduction). It has three phases: a 22-entry loop over a `u8` counter that clears a byte per
slot and calls a setter when a slot's word matches one of several symbols; a block for the selected slot; and a
second 22-entry loop. In the second loop, the selected slot sets a byte flag in each of its racers and every other
slot clears it.

The source change, and the measured result before and after (scores, the judge used):

Scored with `fast_judge.py` (the app's judge) and confirmed by `setup.py try` (the app's own verdict, recorded 0).

1. Phase 1. The counter is a `u8 i`, which gives the target's per-block `andi` remasks. The slot predicates use
   explicit `&` and `|` (`(((u8)a != 2) && ((u8)a != 3)) & ((u8)a != 4)`, then `((i == 2) || (i == 3)) | (i == 4)`):
   2446 -> 1191 in isolation.
2. The record offset goes into a local before `*(SYM + off)`, a separate local per arm. The symbol pseudo then
   lives for 1-2 insns and `loop.c` does not hoist it: 1191 -> 535 -> 300.
3. Phase 3 reuses phase 1's `i`: 300 -> 240.
4. The word compared in phase 1's `else if` goes into a fresh local, `else if ((cur = *(s32 *)(p + 0x3B0)) == SYM)`:
   240 -> 25. Before this, the read went through a temp the other arm also used.
5. Phase 3's selected inner loop keeps its offset in one variable that is set several times. The condition ends
   with a comma expression that recomputes the next offset:
   `while (jm = j & 0xFF, cnt = BD[off], off = idx, off <<= 2, jm != cnt)`.
   This fixes the loop's rows but swaps `t0`/`t1`.
6. The else arm's head. The target reads `move a2,v0; sll v1,v0,2; addu v1,v1,v0` and the candidate read
   `sll v0,a2,2`. The copy `idx = v` (where `v = i & 0xFF`) made `idx` the head of cse's class: it lives past the
   block in the inner loop, so the multiply read it (cse.c `make_regs_eqv`). The fix has two parts:
   - Build the multiply step by step in one variable: `x = v << 2; x += v; x <<= 2;`.
   - Split the copy: `idx = v | 0; idx &= 0xFF;`. The second set keeps `idx` out of the class, and combine
     removes the redundant `andi`.

   Result: 30 -> 20. A single `idx = v & 0xFF` keeps its `andi` (295). A dead use of `v` after the loop
   (`dummy = v;`) does nothing, because jump deletes it before `reg_scan`.
7. The last `t0`/`t1` swap. The constant `1` (QImode, with a REG_EQUIV) gets its live length doubled in
   local-alloc.c `update_equiv_regs`, so the hoisted `arg & 0xFF` was allocated first. Two changes together fix it:
   - Drop phase 3's outer one-shot `do { } while (0)`.
   - Wrap the else arm, from the copy to the end of its goto loop, in its own `do { } while (0)`, which restores
     the inner pseudos' depth weights.

   Result: 20 -> 0. Dropping the wrapper alone gives 55 (an `a0`/`a1` swap in the selected loop). Wrapping the
   goto loop alone gives 80.

Failed experiments that would otherwise be repeated:

- Rewriting phase 3 as plain `for` loops, or the natural inline helper
  `for (j = 0; off = e * 0x14, j != BD[off]; j++)`, gives 3140-3955. Loop invariants are hoisted that the target
  keeps: the symbol address, `0x16`, and the `D_8024C2E0` load once the store is a struct member.
- An inline helper for the else arm only, taking `u8`, `s32` or `i`, scores 185-490.
- A type grid on the copy and its source (s32/u8/u16/s16/u32): no improvement over 30.
- Extending the source's life with `i = v + 1` emits real code (135).
- Wrapping the selected store in one-shot scopes to raise the constant's weight: 80-100.

What is controlled evidence and what is one function:

One function. Two of the rewrites are now Rust decomp-repair families: `else_if_read_fresh_local` (step 4) and
`byte_copy_mask_split` (step 6). The cse head rule is read from cse.c and the doubling from local-alloc.c. Both
explain the measured rows, but neither was traced with a debugger.
