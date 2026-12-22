---
title: m2c's cursors over one record in an initialiser are member arrays; record members let loop.c hoist the global (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 33-instruction N64 leaf that initialises one record through its parameter (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32
-O2`, the project's profile, unchanged). Two counted loops: three trips clearing five word arrays (0x11C, 0x158, 0x164,
0x140, 0x14C), then four trips storing a pool global into a word array (0x3E4), `0xFFFF` into a halfword array (0x5F8)
and clearing a three-word row of a `[4][3]` table (0xB8) backwards. The target hoists `lui/lw` of the global and the
`ori 0xFFFF` above the second loop and walks the row with one pointer, `addiu $v0, $a0, 0xc0`, stepped by -4.

m2c drafts it with the strength-reduced cursors as locals (`var_v1 += 4`, `var_a1 += 4`, `var_a3 += 2`, `var_a0 += 0xC`,
an inner `var_v0 = var_a0 + 0xC0; ... var_v0 -= 4;` beside a count-down from 2) and `M2C_FIELD(cursor, T *, K)` stores.
The saved best (the draft) scored 1030.

The source change, and the measured result before and after (scores, the judge used):

The plain function written from the target matched at once: one record type for the parameter with array members,
`for (i = 0; i < 4; i++) { r->a3E4[i] = G; r->h5F8[i] = 0xFFFF; for (j = 2; j >= 0; j--) r->rB8[i][j] = 0; }`.
`fast_judge.py`, then `compile_and_diff` (byte-identical, 1030 -> 0). Undoing one part at a time:

| source | score |
|---|---|
| m2c's cursors, loops structured as `for` | 1485 |
| every cursor as the counter's multiple, raw `M2C_FIELD(arg0, T *, K + i * S)` | 1005 |
| plain array casts, `((s32 (*)[3])((s8 *)arg0 + 0xB8))[i][j]` | 300 |
| one-member record views, `((struct { s32 v[1]; } *)((s8 *)arg0 + K))->v[i]`, the row `((struct { s32 v[1]; } *)((s8 *)arg0 + 0xB8 + i * 0xC))->v[j]` | 0 |
| the same with `char pad[K]` views off `arg0` (the row's too) | 300 |
| the same with `char pad[K]` for the 1D arrays and the row's view at `arg0 + 0xB8 + i * 0xC` | 0 |
| the matched record, the first loop's five stores left raw | 0 |
| the matched record, the 0x3E4 store raw | 500 |
| the matched record, the row raw | 790 |
| the matched record, the row as a pointer walk `p = &r->rB8[i][2]; *p-- = 0;` | 1185 |
| the matched record, the inner loop counting up | 0 |

The rule is the one `docs/learnings/finding/struct-member-store-lets-loop-hoist-a-global-read.md` gives for SN GCC 2.7.2:
`true_dependence` lets loop.c move a scalar global's load past a store at a varying address only when that store is
in-struct (`MEM_IN_STRUCT_P`, a member or element of a record); a raw cast store may alias it. It holds for KMC's 2.7.2 too,
for every store in the loop that reads the global (the first loop, which reads none, may stay raw). A record member
(a COMPONENT_REF) is what counts: an array cast is not enough.

Failed experiments that would otherwise be repeated:

The library's chain from the draft (`prove_chain.py --families all`) reaches 450 by spelling (`block_head_fence`,
`const_global_loop_hoist`, `constant_store_unsigned`) and never indexes the cursors. `counter_companion` indexes one cursor
per application; its second child rebases the 0x3E4 cursor on `var_a0`, which itself steps by 0xC: a wrong program (1815).
`indexed_base_records` takes only `&object` bases with one stride.

What is controlled evidence and what is one function:

The table undoes one edit at a time on this one function, all under its own profile. decomp-repair #4242 extends the rule
`scaled_index_word_row_member` to write the indexed form's stores as record views (1005 -> 0 in one child; each site alone
stays 1005). Turning m2c's stepped cursors into that indexed form is on the repair list (request 1797923943-5419, with the
`counter_companion` bug).
