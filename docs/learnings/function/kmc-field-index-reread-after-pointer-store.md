---
title: Two table lookups by one field that the target loads twice: the second read taken into an int local before a store through the pointer
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 38-instruction N64 setter: it gets an object, stores a clamped index into its `s16` field at 0x50, stores two
callbacks at 0x58 and 0x5C, then looks the index up in a byte table and a halfword table and stores the results at
0x62, 0x52 and 0x64. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. The saved best (155) read the field in both
lookups after the stores and lost one load: the target has `lh $v1, 0x50($a1); lh $a0, 0x50($a1)` together right after
the clamp's join, ours one `lh` and every register after it shifted (the object in `$a0`, not `$a1`).

GCC 2.7.2's cse keeps one load only while no store comes between the reads: `note_mem_written` sets `var` for every
memory store, and `invalidate_memory` then removes each entry whose address varies, which is any address on a pseudo
register (cse.c, `cse_rtx_addr_varies_p`). So the source read the field once before a store through the pointer and
once after it. sched then hoists both `lh` above the stores (same base, other offsets: no dependence), while the table
loads cannot pass a store through the pointer and stay after them, which is the target's order.

The source change, and the measured result before and after (scores, the judge used):

The app's standalone judge (`fast_judge.py`), each on the saved best:

| source | score |
| --- | --- |
| saved best: stores, then `b = B8[*(s16 *)(p + 0x50)]; v = BC[*(s16 *)(p + 0x50)];` | 155 |
| both lookups before the stores (any order of the four lines) | 155 to 790 |
| `v` lookup before the stores, `b` lookup after them (two loads, the halfword table loaded too early) | 835 |
| `s16 i = *(s16 *)(p + 0x50);` before the stores, `b` from the field after them, `v = BC[i]` | 450 |
| the same with `s32 i` | **0** |
| `s32 i` read between the two callback stores | 0 |
| `s32 i` in a block opened for it (what the rule writes) | 0 |
| `s32 i` used for the byte table instead, the halfword table from the field | 10 (the two `lh` swapped) |

An `s16` local is loaded `lhu` and sign-extended (`sll; sra 0x10`) where it is used; a word local keeps the `lh`.
The app recorded the match (155 -> 0) with the `s32 i` source.

decomp-repair `field_index_reread_split` (rules/field_index_reread_split.json, PR #4085) writes it: one child from the
saved best, judged 0; no child on the matched source.

A twin setter in the same game (same shape, its lookups written halfword table first: `v = D88[..]; b = D80[..];`)
matched the same way (155 -> 0), and confirmed which read takes the local: in both targets it is the *first* of the two
`lh`, the register that indexes the halfword table (`lui $at, %hi(T); addu $at, $at, $v1`). There the local is the
*first* statement's read (`int i` read above the callback stores, `v = D88[i]; b = D80[*(s16 *)(p + 0x50)];`: 0), and
the rule's old child, the second statement's read, scored 10; how many stores the local is read above made no
difference (above one or both: 0). `field_index_reread_split` now tries a site for the first read first, taken only when
the target's first load register indexes the first statement's table, and keeps the old site otherwise (decomp-repair
PR #4088: one child on each function, both 0).

Failed experiments that would otherwise be repeated:

- `volatile` on both field reads, in either order: 920 to 930.
- The halfword result chained into both stores (`p->62 = p->52 = BC[..]`) or read back from 0x62: 1455.
- Every order of the two callback stores and the two lookups (720 orders, `grid.py`): best 165.
- The Deep Permuter's families (`prove_chain.py --families all`, 365 children) and the current library's `propose`
  (108 children): nothing below 155.

What is controlled evidence and what is one function:

The cse rule is read from GCC 2.7.2's cse.c and agrees with every row above (each variant with a store between the
reads has two loads, each without has one). The `s32` versus `s16` local and which lookup takes the local are one
function.
