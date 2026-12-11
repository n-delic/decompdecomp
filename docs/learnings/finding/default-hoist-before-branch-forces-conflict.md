---
title: default hoist before branch forces conflict
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2
evidence: observation
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

A loader's pointer fix-up, repeated four times: load a word, add a base, store it back, load a field through it,
then `if (f < 0) r = ~f; else r = f + base;` and store `r` into that field, then read three halfwords through the
same pointer. SN GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb -mhard-float`. The target keeps the field's loaded value
in $v1 and the result in $v0, with the `addu` of the else arm sitting in the `bgez` delay slot, one `sw` after the
arms, and the first `lhu` after that `sw`.

The source change, and the measured result before and after (scores, the judge used):

Written with `r` assigned in both arms and one store after the `if`, the allocator gave the loaded value $v0 and
the result $v1 (score 410). Two moves together reach 170 (rows left: only registers):

1. Compute the else arm's value before the test (`r = f + base; if (f < 0) r = ~f;`). `r` is then set while `f` is
   still live (the `nor` reads it later), so the two conflict and cannot share a register. Alone this scores worse
   (850): see the next point.
2. Store `r` inside each arm (`if (f < 0) { r = ~f; p->x = r; } else { p->x = r; }`), not once after the join. With
   the store in the join block, the first scheduler hoists the `lhu` above the `sw` (the load has the longer
   chain), so the `lhu` temporary holds $v0 while `r` is live and `r` cannot have $v0. With a store in each arm the
   `lhu` is in the next block and cannot move above it; jump2 then merges the two `sw` tails.

What is left at 170 is the allocation order: the loaded value (4 references, 4 live insns, priority 16) is
allocated before `r` (4 references, 5 live insns because both arm stores count, priority 12.8), so it takes $v0 and
`r` $v1, the reverse of the target. Lengthening the loaded value's life or giving `r` two more references would
flip it; neither was found in a faithful form.

Failed experiments that would otherwise be repeated:

- Declaration order of the five locals (60 permutations): no effect, the pseudos are numbered by first set.
- A separate pointer for the three `lhu` reads, `q = obj`: folded back into `obj` by cse. `q = (T *)rec->data` makes
  an extra `lw` because the field store may alias `rec->data`.
- `r` typed `u32`, the loaded value typed `u32`, operand order of the `addu`: same score.
- Storing `rec->data` after the field load: the first scheduler then hoists the field load and `obj` coalesces
  with the sum (1370).
- The permuter (`prove_chain.py --families all`, 1300 judged variants) found nothing from the 410 source: the code
  sat inside a `#define` that the previous agent wrote around the repeated block, and the families read the
  function body, where only `FIXUP(...)` calls are visible. The two steps exist as families
  (`default_*`/`else_into_default`, `join_store_into_leaves`, `store_tail_into_arms`) but the first alone scores
  worse, so they need a lookahead of two on the expanded text.

What is controlled evidence and what is one function:

One function, four instances of the shape. The scheduler and allocator reasoning comes from `passes.py` and
`explain_regs.py` dumps of the variants; the 170 is the app's judge.
