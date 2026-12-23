---
title: a menu input handler typed from its matched neighbours' records, two store statements from exact at the first compile
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

A 982-instruction N64 menu handler: a loop over the players that reads each pad's pressed, held and repeat halfwords, a
jump table over seven menu rows, `% 21` remainders (`mult` by `0x30C30C31`, `mfhi`) of a table word in nearly every
statement. The saved best was m2c's draft at 41186, a `goto` loop with 13 stepped cursors and offsets; two earlier
sessions had left it as too far.

**What worked.** Don't tune the draft. Read the target once and write it with the record types the matched caller and the
matched functions beside it already declare: a `[][4]` table of 0x44-byte records, one 0x30-byte record per player for
what the draft had as six symbols, `[][21]` byte tables. One `for (player = 0; ..)` with every access subscripted by
`player`, `switch` for the comparison trees, each `switch` case's calls written whole. First compile: 60 (app judge).
Every spilled cursor (`0x34($sp)` to `0x6C($sp)`) and saved register came out right with no attention paid to them.

Then one step, 60 -> 0: `lw $t0, 0x1C($sp)` (a const global hoisted out of the loop) came after the neighbouring store and the
target has it before. The two stores were written in the target's store order; the source has them the other way round,
`B[player] = LIMIT; A[player] = dir;`. The `.greg` and `.sched2` dumps show why:
reload reads the spilled value right before the store that uses it, and the second scheduler puts the other store in between. The library's
`independent_statement_swap` makes that child.

What each m2c shape costs, put back alone into the exact source (isolated judge):

| shape | score |
| --- | --- |
| the loop as a label and a backward `goto` (no loop pass, so nothing is hoisted) | 52986 |
| a call's arguments set in the arms of three cases, the call behind a shared label | 10045 |
| the last of those cases with its remainder split at the join too | 11258 |
| the hoisted global without `const` | 2427 |
| a comparison tree of nested `!=` for a three-case `switch` | 1160 |
| the second word of a two-word array as a symbol of its own | 115 |
| `((x == 4) \| (x == 6)) != 0` for `x == 4 \|\| x == 6`, `(a != 0) & (b == 1)` for `&&`, `-(f != 0) \| 1` for `f ? -1 : 1`, `x / 21 * 21 == x - 6` for `x % 21 == 6` | 0 |

So the last row needs no rewriting. The library gets the others back: `nested_goto_loop` (73), `goto_shared_tail` and three times
`branch_call` (0), `const_global_loop_hoist` (0), `embedded_if_tree_switch` (135), `neighbour_symbol_rebase` (0). The split
remainder is decomp-repair's rule `m2c_split_remainder_table_arms`.

**What didn't.** The hoisted global read into a local first (`t = LIMIT; A[player] = dir; B[player] = t;`): 435, the read is no longer
hoisted. `pos += 4` for the second `T[player] + 2`, and a record member for the first store: no change.

What is controlled evidence and what is one function: the table is controlled (one shape put back into a known exact
source at a time). That the neighbours' types give a near match at once is this function and others like it.
