---
title: KMC GCC -O2 track-slot reset, a 2-aligned record copy and one element store through a pointer to the whole record
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 176-instruction N64 leaf (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile) that copies a
0x32C-byte record from a pointer global into a global, sets three halfword members to -1 and the first to 0x5A, then
walks the record's 0x50-byte slots: three "first slot with flag bit N" searches, twenty halfwords cleared and two
halfwords set to 0x2D per slot, with an empty three-pass counting loop at the top of each pass. The app had split the
record into separate symbols (`G` at +0, three `s16` globals at +2..+6, the count at +8, the slot array's first two
members at +0x28 and +0x2A). Saved best (an m2c draft with the copy written as aligned words only): 8945.

Three things in the target name the source:
- `or $v0, $a2, $a3; andi 3; beqz`, an lwl/lwr+swl/swr 16-byte loop, an lw/sw loop, a 12-byte lwl/lwr tail: GCC's
  movstrsi for a record assignment whose alignment is below 4. `G = *P;` with a record of 0x32C bytes whose widest
  member is `s16`/`u16` gives exactly this; a 4-aligned record gives only the lw/sw loop.
- in the slot loop, the members' addresses hoisted as `addiu $t2, $a2, -2`, `addiu $t1, $a2, 2`, `addiu $t3, $a2, 0x2a`,
  `addiu $t0, $a2, -4` from one register: cse relating members of one global record to a register already holding
  another member's address, so the split symbols are one record in the source.
- one store per slot formed `addu $v1, $v0, $t0; sh $a3, 0x2c($v1)` (base register plus scaled index, then the
  member's offset) while its neighbour is `lui $at, %hi(G+0x2A); addu $at, $at, $v0; sh $a3, %lo(..)($at)`, and the
  loop's count test is `lh $v0, 8($t0)`.

The source change, and the measured result before and after (scores, the judge used):

App judge through `fast_judge.py`, confirmed with `compile_and_diff`:

| step | score |
| :-- | --: |
| saved best (m2c draft spelling) | 8945 |
| typed rewrite: one `TrackData` record (`s16` header members, `TrackSlot slots[9]` of 0x50 bytes at +0x28, pads to 0x32C), `gTrackData = *D_801410E4;`, `for` loops on `s16` counters, member names everywhere | 1745 |
| the three -1 stores as one chain, `G.marker = G.first = G.slot = -1;` (the other five orders of separate stores: 1070-1740; `slot = first = marker`: 1325) | 800 |
| the second 0x2D store through a pointer to the record set just before it, `td = &gTrackData; td->slots[i].unk4 = 0x2D;` (or `{ __typeof__(G) *p = &G; p->slots[i].unk4 = 0x2D; }`) | 0 |

The last step works because a named global's element member is folded into the symbol (`G+0x2C` with the index added),
while a pointer local keeps the record's address in a register. Set just before the store, after the inner loop, the
register is related by cse to the marker member's register (`a2 - 4`) and loop.c hoists it last, so it has the shortest
life among the four hoisted addresses and global.c gives it `$t0` as the target does. The count test reads `8($t0)`
through cse's related value; written as `td->segmentCount` in the same block, cse folds it back to the absolute address.

decomp-repair: `constant_store_chain` already offers the chain as its first child; the last step is the JSON rule
`global_record_element_store_pointer` (#4740). `block_move_struct_assign` offered nothing on m2c's draft of the copy
(request 1797983819-673e).

Failed experiments that would otherwise be repeated:

- A pointer to the element instead of the record, `{ __typeof__(G.slots[i]) *e = &G.slots[i]; e->unk4 = 0x2D; }`: 450.
- The pointer set at the top of the loop body: 260 (right code, but it is hoisted first, lives longest and takes
  `$t2`); set after the first `if`, after the empty loop or before the inner loop: 620-1435 (after a join label cse has
  no related register, so the pointer gets its own `lui`/`addiu` and is not hoisted).
- The loop's count test through the pointer (`while (i < td->segmentCount)`): 290 when set in the same block (cse
  folds it), 765-1510 when the pointer is set before the loop or at the declaration (the copy's destination then
  takes the pointer's register).
- Every member through the pointer: 5855-6645 (the slot flags and the -1 stores are absolute in the target).
- The chained 0x2D stores (`unk2 = td->unk4 = 0x2D` and the other orders): no better than two statements.

What is controlled evidence and what is one function:

One function. Every row was judged by the app's judge on the same source with one change; the register explanation
was read from passes.py's allocation table (priority = refs * floor_log2(refs) / live length, equal refs, the hoist
order deciding the live lengths) and the cse dump, and is otherwise a hypothesis about cse.c and loop.c.
