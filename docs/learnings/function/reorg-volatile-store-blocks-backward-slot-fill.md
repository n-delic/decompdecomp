---
title: a branch slot the target fills from the fall-through, blocked by reorg's volatile resource flag (counter guard after zero stores)
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

What the function looked like: a 184-instruction level loader (an else-arm that clears a dozen globals, sets eight
records' fields to 0 and 0x4E22, then walks a list counting two kinds of entry). The loop is guarded by
`if (i < list->count)` right after two zero stores to globals (`F0C = 0; F00 = 0;`). Three agents stopped at 60 with
one row: the target has `move $a3,$zero` (the kind counter `n`) right after `li $v0,0x4E22` and fills the `blez`
slot with the fall-through's `addiu $a2,$a0,4`; ours put `move $a3,$zero` in the slot.

Why (read in the SN 2.7.2 source, `reorg.c`, `cse.c`, `combine.c`, `global.c`):

- Ours: cse made `i` equivalent to the older register holding 0 (`n`), so the guard compared `n`; combine folded the
  zero into the compare (`blez`) and, `n` being live after, put `n = 0` back at the compare's place, deleting the early
  set. reorg's backward scan (`fill_simple_delay_slots`) skips the two-word `sw` macros and takes that `move`.
- The target: `i = 0` set before `n = 0` (so the compare keeps `i`; combine moves *its* set next to the `lhu`), and the
  backward scan finds nothing. `resource_conflicts_p` returns true whenever either set has `volatil`, and
  `mark_set_resources`/`mark_referenced_resources` *assign* `res->volatil` from each MEM (the last one marked wins). A
  volatile first store of the run (the last the backward scan marks) rejects `move $t0,$zero` above it; the guard's
  bound read volatile and *before* the stores sets `needed.volatil`, which no later load resets, and rejects
  `move $a3,$zero` and everything back to the call. With the slot empty, the fall-through's first insn fills it.
- The register pair: `n` (set early, live 74) must out-rank `i` (9 refs, live 42, 0.64) in
  `floor_log2(refs) * refs / live`; with `i = 0` out of the old fence (8 refs, 0.57) `n` needs 15 refs, which five
  extra `do { } while (0)` levels around `n = 0;` give (flow.c weights references by loop depth).

The source change (each step judged with `fast_judge.py`, the match confirmed by the app):

| state | score |
| --- | --- |
| saved best (`if (i < list->count)`, `n = 0` in the `v = 0x4E22` fence, `i = 0` before the stores) | 60 |
| `c = list->count;` before the stores, `if (i < c)`, `volatile` on the first store's extern and on `count`, `i = 0;` before the fence | 35 (registers `n`/`i` swapped) |
| plus `n = 0;` five `do { } while (0)` deep | 0 |

Each part alone: field not volatile 60, extern not volatile 60, bound read at the `if` 120, `i = 0` left before the
stores 240, ladder one to four deep 35. Scaffolding the match relies on: the two `volatile` qualifiers, the bound local
and the five-deep ladder (no behaviour change). decomp-repair `reorg_volatile_slot_block` offers the whole combination
(without the ladder and one to six deep) as single children.

Failed experiments that would otherwise be repeated: `prove_chain --families all` (no child of 14 beat 60); `n = 0`
in eight other places; `0 < list->count` (gcc folds the u16 compare to `beqz`, frame 0x18: the target's 8-byte frame
hole is the dead compare pseudo combine leaves behind a `(use)`, so the compare must stay `i < bound`); `c > 0` (right
registers, `beqz`, frame 0x18); a volatile *cast* on the store (moves its address into `$v0`); both stores volatile
with the bound read at the `if` (the volatile `lhu` then follows the store, 290); `for`/`while`/goto loop shapes
(450-530); other SN 2.7.2 builds (thousands).

What is controlled evidence and what is one function: the reorg and combine rules are read from the compiler's source
and each was reproduced by moving one statement; the qualifiers and ladder depth are this one function.
