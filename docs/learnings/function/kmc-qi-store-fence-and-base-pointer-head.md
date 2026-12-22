---
title: A save-slot menu handler: a do-while(0) fence orders a QI store after a halfword store, and an array base pointer set first (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 265-instruction menu handler of an N64 racing game (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`, frame 0x48).
It moves a cursor with two buttons, then on a third copies a 0x5DC-byte save record out of a slot table
(`dst[pad] = *(slots[cursor].e + sel[idx]);`). It then ends in five stores indexed by the pad: an entry pointer into
a 0x30-stride table, a halfword cursor (`D_8016D172[p]`), a byte flag (`D_800E2474[p] = 1`), a word flag, and a
halfword selection (`D_80141592[p] = D_800E2198[idx]`).

The source change, and the measured result before and after (scores, the judge used):

All scores are from fast_judge, and the final one is the app's linked judge ("status matched best 0").
- Struct copy: the record needs an `s32` member to be word aligned. A byte-only record copies with `lwl/lwr`.
  With alignment it is the movstr loop of 16-byte blocks plus 12 bytes. 10529 -> 4439.
- Frame 0x40 -> 0x48: `if (a == 0 && b > 0) { b--; } else { a--; }` written as nested ifs with `a--` in both
  arms. Each copy of a halfword global's decrement leaves its own dead sign-extension pseudo with a stack slot.
  4439 -> 4020. Rule `and_compare_else_nested_both_arms`.
- Copy address order: `slots[c].e[j]` -> `*(slots[c].e + j)`. The inner product is computed first, as in the
  target. 4020 -> 960. Rule `member_array_element_pointer_sum`.
- The tail, 870 -> 0. In sched1 the halfword store `D_8016D172[p] = cursor` has priority 5: the cursor load
  truly depends on the earlier cast-form (non-MEM_IN_STRUCT) table store, and a load costs 3. The byte store
  `D_800E2474[p] = 1` has priority 3, and the two stores have no dependence. Two `(plus reg sym)` addresses with
  different symbols never conflict in sched.c's `memrefs_conflict_p`. So backward list scheduling put the halfword
  store after the byte store, but the target has it before. No statement order or array/cast spelling fixes that
  (hill-climbs over about 2,500 variants stayed at 525). What fixes it is a `do { } while (0)` around the trailing stores
  (`D_8016D172`, `D_800E2474`, `gMenuButtonPressed`, `D_80141592`). Its loop notes make sched1 flush the pending
  memory lists, so the stores keep source order. Since the cursor and both constant 1s then share `$v0`, sched2's
  anti-dependences hold that order.
- The array base held in a pointer local set first: `e = D_80168F70;` after `p = padIndex;`, then
  `i = D_800E2186;`, then `... = &e[p];`. This gives the target's `la a3` ahead of the `lh`. Set right before the
  store it scores 450, and without it 485. With it: 50. Queued as repair request 1797972184-e3d2.
- Last: `do { i = D_800E2186; } while (0);`. flow.c weighs a reference inside a loop by its depth, so the index
  pseudo gets 4 references and outranks the `p * 0x30` pseudo in local-alloc (index in `$v1`, the product in
  `$a0`). 50 -> 0. The permuter's `local_weight_ladder` finds this step by itself.

Final tail:

```c
p = padIndex;
e = D_80168F70;
do {
    i = D_800E2186;
} while (0);
*(SaveEntry **)(gLookupTableA + p * 0x30) = &e[p];
do {
    D_8016D172[p] = menuCursorIndex;
    D_800E2474[p] = 1;
    gMenuButtonPressed = 1;
    D_80141592[p] = D_800E2198[i];
} while (0);
return;
```

Failed experiments that would otherwise be repeated:

- Making the table store MEM_IN_STRUCT (`gLookupTableA[p].entry = ...` with a 0x30-byte record) frees the cursor
  load. sched1 then hoists it to the top with a long-lived register, and sched2 moves the halfword store back
  after the byte store: 1275-1355.
- A pointer local for the byte store (`u8 *t = D_800E2474; t[p] = 1;`) or a plain `{ }` block: 770. The fence is
  the loop notes, not the pointer. The permuter's `array_store_pointer_fence` child, a do-while around such a
  pointer store, scored 455 for that reason.
- Reading the cursor into a local before the table store: 1225. Volatile casts at the store sites give the order
  but keep the addresses unfolded: 1165. `extern volatile` on the arrays: 2100-4140.
- `for (;;) { ...; break; }` works as the trailing fence (0) but not as the index fence (450).
- SN 2.7.2 profiles: 1705, or about 20000. `-mips2`: no change.

What is controlled evidence and what is one function:

Verified on this one function: each step above was judged alone and together, and the match is the app's linked
judge. The scheduler mechanism comes from reading gcc-2.7.2-kmc's `sched.c` (`true_dependence`,
`memrefs_conflict_p`, `priority`, `rank_for_schedule`, `adjust_priority`) and the `-da` sched/lreg dumps of the
candidates (passes.py). It explains why no reorder works and why the fence does, but it was not tested as a
controlled case beyond this function.
