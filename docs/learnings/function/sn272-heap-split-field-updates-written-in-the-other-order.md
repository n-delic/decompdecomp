---
title: Three field updates of a heap block split sat in the target's order only when written in another one (sn-n64-272-0006, 160 -> 0)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function looked like: an 82-instruction N64 allocator. It walks a free list, aligns the block's start to a
size read from a table, and when the request fits it records an allocated block and moves the free block's start, end
and size (`b->start += n; b->size -= n; b->end += n;`). Its per-function profile was `sn-n64-272-0004` with the flags
above; the saved best stood at 160 for 54 attempts, with a search's fence round the size update:

```c
{ Blk *__fence_b; do { __fence_b = b; } while (0); __fence_b->size -= n; }
b->end += n;
```

Two places differed: an `lw` of the size two instructions early before an `sltu` (its register swapped with the sum's), and
the `lw`/`subu`/`addu`/`sw` run of the three updates.

The source change is the fence opened, the last two updates exchanged, and the sibling build of the compiler:

```c
b->end += n;
b->size -= n;
```

| C | build 0004 | build 0006 |
|---|---|---|
| the saved best | 160 | 225 |
| its fence opened | 545 | 435 |
| the two updates exchanged, the fence kept | 660 | 445 |
| both | 850 | 0 |

(Isolated judge, version 2 scores; the app's own trial was exact and applied the profile for this function only.) The
early `lw` before the `sltu` is right under build 0006 whatever the updates look like, so it named the compiler: no
order of statements under build 0004 moved it in the earlier attempts. The target stores start, size, end; build
0006 gives that from the source order start, end, size, and gives start, end, size from the target's own order. So
under build 0006 don't copy the target's store order into the C: try the neighbouring orders. Why the scheduler
exchanges them was not looked into.

Library family: `fence_unwrap_slide` (a fence opened and its statement slid past a neighbour, one child). It read only
`do { S } while (0);` and passed over the scratch-copy fence that `local_read_fence` writes; it reads that one too since
decomp-repair #3837, and `scaffold_strip`'s plain form writes it out as well (it had left
`{ Blk *__fence_b; { __fence_b = b; } __fence_b->size -= n; }` behind).

Why the app had not found it: the family offered no child for this fence. `profile_climb.explore_usual` replayed from the saved
best with the isolated judge, build 0006 as the profile matched functions use: with the older library it ends at 220 after
202 compiles; with the new one it is exact after 163 (`fence_unwrap_slide`, the 161st child of its chain, of 200 it may judge). It
now judges the children that open a fence first when the profile is another compiler's: exact after 14.

Failed experiments that would otherwise be repeated:

- The matched sibling 82-instruction function next to it is another routine (it carves a given address out of the same
  list), and its C is of no use here beyond the list's types.
- The same C under `sn-n64-272-0001`, `gcc-2.7.2-kmc` and `sn-n64-281` (the fence opened, the updates in the target's
  order): 1760, 5522 and 595.
- The size update written before the start's: 865 under build 0004, 460 under 0006.
- `-O1` under build 0004: 1285 for the saved best.

What is controlled evidence and what is one function: the table is one function, each cell one compile.
