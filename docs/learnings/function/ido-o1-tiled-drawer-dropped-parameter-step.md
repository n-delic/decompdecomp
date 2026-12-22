---
title: IDO -O1 tiled texture drawer, a parameter step m2c dropped and a packet constant between its coordinates (1075 -> 0)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
families: packet_word_constant_middle_dropped_parameter_step, split_assign_compound_fold
---

## What the function looked like and the exact compiler and flags

An N64 puzzle game (IDO 5.3, `-O1 -mips1`), a 1,685-instruction drawer that loads a texture strip by strip: a loop over
the rows left, a `switch` on the pixel format in each of its two arms, seven display-list packets a case. The saved best
stood at 1075 with 151 register rows, four reordered rows, one extra and one missing. The register rows were nearly all
`$t1` and `$t6` exchanged, and looked like the problem. They were not: the one missing row was.

## The source change, and the measured result before and after

Three edits, scored on the saved best:

| Edit | Alone |
|---|---|
| 1. `n = (b - a); n += 1;` written `n = (b - a) + 1;` | 975 |
| 2. `x << 12 \| y \| 0xF4000000` written `x << 12 \| 0xF4000000 \| y`, as every other packet of the function has it | 1195 |
| 3. `arg7 += step;` followed by `arg3 += step;` | 1855 |

1 and 2 together 1095, 1 and 3 together 1755, 2 and 3 together 100, all three 0 (byte-identical in the app).

Edit 3 is code the draft lacked. The target ends the loop's first arm with `b L; addu $a3, $a3, $t1`: the source steps
the texture's top row with the screen row, but the row count was taken before the loop and nothing reads the parameter
again, so m2c left the dead sum out. At `-O1` IDO keeps it. The step goes after the other parameter's: written before it,
the function scored 935 with every instruction right and 187 register rows.

IDO `-O1` hands out temporaries in rotation through the whole function, so each edit renames everything below it. That is
why single edits score worse and only the set is exact.

## Failed experiments that would otherwise be repeated

- Edit 1 as `n = (b - a) + 1` with nothing else changed was scored 1115 by an earlier agent on another revision, and
  dropped for it.
- `prove_chain.py --families all` on the saved best: `split_assign_compound_fold` to 975, then stopped at its cap of 400
  judged children, 4,607 of that step's children unjudged.

## What is controlled evidence and what is one function

One function. Look at the rows marked missing or extra before the register rows: a missing `addu $aN, $aN, $tM` in a slot
is a parameter's step that m2c dropped as dead. decomp-repair `packet_word_constant_middle_dropped_parameter_step`
(#4470) offers edits 2 and 3 as one child (1075 -> 100); `split_assign_compound_fold` then gives 0.
