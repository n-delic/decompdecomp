---
title: A 2D table entry stored to a global and read back through it as a record member lets the load pass the store (360 -> 0)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 28-instruction N64 function: it clears a selection index, works out the entry of a table with 5 columns of 8-byte
records, stores the entry's address in a global and passes two fields of what the entry points to on to a helper. Its
saved profile was the sibling build, `sn-n64-272-0004` at `-O2`, and the saved best 360: m2c's staged byte sum
(`temp = row + (row << 2); p = (temp << 3) + ((column * 8) + TABLE); v = *p; G = p;`) with the call in a one-shot fence.
In the target the entry's first word is loaded before the global is stored (`lw $v0, 0($v1); lui $a1; sw $v1, %lo(G)($a1)`).

The source change, and the measured result before and after (scores, the judge used):

`G = &TABLE[row][column]; call(G->list->values, X, G->list->count);`, with `G` and `TABLE` typed as the record.
Isolated judge, no fence, all under `sn-n64-272-0006 -G0 -mips3 -O2 -mgas`:

| C | Score |
| --- | --- |
| m2c's byte sum in a local | 1000 |
| the subscript, still in a local, a plain `void **` read | 565 |
| the global set directly, byte sum kept, record read back through the global | 525 |
| the global set directly from the subscript, plain read back (`v = *G`) | 180 |
| the same with the read as a record member (`v = G->list`) | 0 |

The last row is order only: a load through a plain pointer is a scalar access and stays behind the store to the scalar
global, while a record member at a varying address cannot be that global, so the scheduler may move the load up.
The app recorded 0 through a compiler trial. decomp-repair rule `stored_row_entry_readback` makes the whole step from
the m2c draft (1000 -> 0 as one child).

Failed experiments that would otherwise be repeated:

- The matching C scores 755 under `sn-n64-272-0004 -O2`, 1255 at `-O1` with either SN build and 1950 under KMC GCC 2.7.2
  (`-G0 -mips3 -mgp32 -mfp32 -O2`), while the m2c draft scores 430 under `0004 -O2` and 1000 under the right profile. The
  draft's score ranks the two builds backwards.
- The right subscript and record read with the address kept in a local first: 550.

What is controlled evidence and what is one function:

One function, each row a one-step change of the same source. The alias explanation is read from the order rows, not from
a scheduler dump.
