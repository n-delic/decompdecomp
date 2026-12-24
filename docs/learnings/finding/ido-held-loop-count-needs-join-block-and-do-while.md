---
title: IDO -O2: a loop bound held in one register, read again only on the path through the calls, is a guarded do-while whose if ends in continue
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-24
---

What the function (or case) looked like and the exact compiler and flags:

A 283-instruction N64 scan of two pointer lists of a manager record with a four-case `switch` inside. The inner loop's
count is in `$v0` from the guard on (`lbu $v0; blez $v0`). A mismatch goes straight to the test (`bnel $a0, $t2`, the
counter's step in the slot); only the path through the calls reads the manager and the count again, just before
`addiu $s1, 1; slt $at, $s1, $v0; bnez $at; addiu $s0, 4`. The plain `for` reads both on every path, gives the count
`$t1` (every later temporary one off) and ends in a `bnel`.

The source change, and the measured result before and after (scores, `fast_judge` under stock ido-5.3; 5 of the final
150 points are the table size and the rest the table's data, see below):

| Edit, in this order | Score |
|---|---|
| typed records, `for (j = 0; j < g->n2; j++) { if (g->list2[j] == x) { if (.. calls ..) { switch .. } } }` | 1335 |
| `j = 0; if (g->n2 > 0) { do { if (..) { if (..) { .. } continue; } } while (++j < g->n2); }` | 330 |
| `pv = g->list1[i]`: the tests read `pv->a0`, the calls name `g->list1[i]` (the target's `move $v1, $a0`) | 235 |
| each arm `if (C) { .. } else { break; } return 1;`, one `return 1;` after the switch | 195 |
| the switch subject written as the member in the guard and in the `switch`, no local | 190 |
| `v = g->list2[j]; if (v == x) { if (v != NULL && f(v) ..` (the `bnel`'s operand order) | 185 |
| the call's result kept in `r`, an empty `if (r) {}` after `pv`'s load (`$v0` to `$v1`) | 150 |

- The `continue` seems to keep the empty join after the inner `if` as a block that leads only to the loop's test, which
  is where uopt can place the two loads. Read from the output, not from uopt's listing.
- The `for` with the same `continue` is worse (2265): uopt then compares the stepped offset with `n * 4` and drops the
  counter. The do-while without the `continue` stays at 1330. The two only pay off together.
- The `else { break; }` matters beyond the branch targets. With `return 1; } break;` they are right too, but a later
  arm's `bnez` gets the argument move in its slot, where the target has the move above and a `nop` (505 against 205).

The target's table has four entries, so the source needs `ido-5.3-tables4`, whose VM was not running. To check
without it: compile with a fifth label under stock ido-5.3 `-S`, delete the listing's fifth `.word`, change `bgeu .., 5`
to 4, run the pack's own `as0` and `as1` with the flags `cc -v` prints. On an unedited listing this gives the same words
as `cc -c`; on the last source all 283 instructions agree with the target.

Failed experiments that would otherwise be repeated:

- 45 combinations of five loop forms and nine ways to skip: 1330 at best without this pair. `goto` loops 3130 to 5295,
  every condition its own `continue` 4600.
- `pv` for the calls as well (one register, no copy); the same local for `v` and `pv`; `s32` or `u8` results on the
  callees; `if (r) {}` before `pv`'s load. None moves `pv` off `$v0`.
- Swapping the sides of `list2[j] == x`: identical code. The compare through the local but the call on `list2[j]`: the
  count moves to `$v1`.

What is controlled evidence and what is one function:

One function. The scores are measured; the reasons are inferred. The empty `if (r) {}` is scaffolding.
decomp-repair #5268 has the six steps as rules (`ido_held_count_guarded_do_continue` and five more).
