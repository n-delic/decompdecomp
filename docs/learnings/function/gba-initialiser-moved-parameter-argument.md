---
title: A GBA initialiser: the parameter the target moves into r0 is the call's argument, and is a whole word (465 -> 0)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags: a 21-instruction record initialiser of a GBA
game (`old_agbcc -mthumb-interwork -O2`): one byte store of the second parameter, one call whose result goes into a
word field, then constant stores. The target moves the second parameter into r0 (`adds r0, r1, #0`) before the byte
store and the `bl`. The m2c draft passed the call nothing and typed the parameter `s8`. The saved best (15, three
register rows) kept both and added `arg0 = arg0_in; arg0_in = 0;`; 688 automatic trials had not moved it.

The source change, and the measured result before and after (scores, the judge used): pass the parameter to the call
and declare it `s32`. The app's judge records 0. From the saved best (15), isolated judge:

| passes the argument | `s32` parameter | scaffolding stripped | score |
| --- | --- | --- | --- |
| | | | 15 |
| | yes | | 15 |
| yes | | | 420 |
| | | yes | 120 |
| yes | yes | | 120 |
| yes | | yes | 510 |
| | yes | yes | 120 |
| yes | yes | yes | 0 |

From the draft (465): argument alone 860, `s32` alone 465, both 360; `inferred_record_layout` alone 120. With the new
decomprepair family `arm_moved_param_argument` (argument and width as one child, read from the target's move):
draft 465 -> 120 (`inferred_record_layout`) -> 0 (`arm_moved_param_argument`), and saved best 15 -> 0 as the combined
step `arm_moved_param_argument+statement_slide` (`prove_chain.py --combine 8`; each alone is no better, so a greedy
chain stays at 15).

Failed experiments that would otherwise be repeated: a `u8` parameter passed on is extended first
(`lsls r0, r1, #24; lsrs r0, r0, #24`, 310 on an otherwise clean source). `prove_chain.py --families all` with
decomprepair 0.6.704 stopped at 15 from the saved best and no child of any family passed the call an argument.

What is controlled evidence and what is one function: the score table and the chains are measured on this one
function. That a narrow parameter is extended before it is passed, and a plain move says it is a word, follows from the
judged variants here.
