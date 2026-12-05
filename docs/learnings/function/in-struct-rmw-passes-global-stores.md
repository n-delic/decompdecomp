---
title: A struct-member read-modify-write passes scalar global stores
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A 23-instruction N64 menu push (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own flags; `search_flags`
ranked every variant equal): store the current index and `&cur->items[idx]` into the new record, save `cur`, clear the
index, make the record current, then `rec->flags &= ~0x17` and `rec->prev = saved`. The target loads `flags` into `$v0`
right after the item address is computed, above the two global stores, with the `-0x18` mask in `$v1`.

The source change, and the measured result before and after (scores, the judge used):

185 -> 0 (`fast_judge.py`, then `compile_and_diff`), three edits that only work together:
- `t = base + idx * 0x18; ... (t + 0x18)` -> `t = base + (idx * 0x18 + 0x18); ... t` (120 alone);
- the flags update written through a struct member, `((struct { char pad[8]; s32 v; } *)p)->v &= ~0x17`, every other
  field left as an `M2C_FIELD`/raw-offset dereference (290 alone; with the fold 225);
- that statement moved above `saved = cur; idx = 0; cur = p;` (any spot above the global stores; exact with the other
  two).
Hypothesis, from sched.c `true_dependence`/`anti_dependence` in the reconstruction source: an `in_struct` access through a
varying address is never taken to alias a fixed-address scalar, so the struct member's load is free to move while
plain dereferences are pinned below the globals; the moved statement changes the flags pseudo's live range, and
local-alloc then gives it `$v0` ahead of the mask.

Failed experiments that would otherwise be repeated:

- Every field a struct member (a `Menu *` parameter): 1515 at every statement order; the other stores sink below
  the global stores.
- Flags read into a local before the stores (any position), raw: 225-275 (`$v0`/`$v1` swapped); the local after
  `idx = 0`: 120, registers right but the load can no longer rise above the global store.
- `-O1`, `-g`, `-O3`, `-G8`, `-fno-strength-reduce`: no better.

What is controlled evidence and what is one function:

One function. decomp-repair's `in_struct_rmw_hoist` family emits the combination as one child.
