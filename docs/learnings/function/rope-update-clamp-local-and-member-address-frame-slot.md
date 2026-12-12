---
title: a ?: clamp held in one comparand/result local, and two member reads through their address for the last frame slot
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

A 565-instruction N64 rope update (SN GCC 2.7.2, `sn-n64-272-0001`, `-G0 -mips3 -O2 -mgas -meb -mhard-float`). The
saved best was at 88 with 24 rows left: the clamp before the second square-root call (`d[0]` in `$a2` where the target
has `$a3`, `len*len` in `$t1` against `$t0`, the comparand in `$t0` against `$a0`), and every argument spill slot 8
bytes high (`0x3c`/`0x44` against `0x34`/`0x3c`) because a `volatile s32` pad sized the frame from below the spills.

The source change, and the measured result before and after (scores, the app's standalone judge, confirmed in the app):

| edit | score |
| --- | --- |
| saved best (the clamp as a call argument `h((L*L - 0x10000 < X + Z) ? 0x10000 : L*L - X - Z)`) | 88 |
| the clamp as one local: `r = L*L - 0x10000; if (r < X + Z) r = 0x10000; else r = L*L - X - Z; h(r)` | 8 (frame rows only) |
| the `volatile` pad removed (frame `0x80`, target `0x88`, every spill at the target's offset) | 24 |
| two of the three closing copies read through the member's address: `vel[0] = *&D[i].vx; vel[1] = *&D[i].vy;` | 0 |

The local is both the comparand and the result, so it is one pseudo live across the whole test with the call
argument's copy preference for `$a0`; global.c then puts the test's rounding copies and squares where the target has
them (hypothesis from the `.greg` priorities and `explain_regs.py`, not traced in global.c). The ternary assigned into
the same local (`r = (r < X + Z) ? ...`) gave 78; a local for the squares' sum 1573.

The frame: the target has three unread 8-byte reload slots above the argument spills, the candidate two (`.lreg`
"ST_REGS or none": the first sway-table read's address and the `vy +=` halfword). A third comes from two straight-line
reads of one symbol whose address is a sum (byte-arithmetic-table-reads-leave-a-frame-hole.md): the struct member read
`D[i].vx` is one address and makes none, `*&D[i].vx`, `*(s16 *)&D[i].vx` and `*(s16 *)((u8 *)D + i * 0x344 + 0xC)`
each make it. Exactly two of the three copies (any two) gave 0; one or all three left 24 or changed the code (829).

decomp-repair families: `ternary_comparand_result_local` (88 -> 8 on the saved best, its first child) and
`copy_run_field_address_read` (from that 8, which still has the `volatile` pad: the reads alone 32, with the unread pad
removed in the same child 0). The chain 88 -> 8 -> 0 runs from the app's saved best with the two families.

Failed experiments that would otherwise be repeated:

`T.vy = T.vy + ...` for `+=`, `s16` declarations of the sway-table global, `abs` and table-read spellings, a `h`
split, three reads of the sway table, every `T.*` read as byte arithmetic, the closing copies through the off-local
`T`, inline `i * sizeof` instead of the offset local (10779), and the neighbour function's sway spelling (3024) all
left the frame at `0x80` or broke the code. `prove_chain --families all --max-judged 0` from the 24 state judged 1311
children and found only an unfaithful array resize (13).

What is controlled evidence and what is one function:

One function; the scores are the app's judge. The slot mechanism of the address sum is the controlled finding cited
above; that a member read through its address makes the same sum is measured here only.
