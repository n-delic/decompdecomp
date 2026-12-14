---
title: sn281 byte sum declaration and operand order
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 34-instruction N64 leaf in a bowling game: it reads three byte fields (`0xF`, `0x10`, `0x11`) of a record, adds them
to the parent record's halfword (or to nothing when there is no parent), stores the sum as a halfword and prints it
with `sprintfToBuffer`. Saved best 75 under the project's KMC GCC 2.7.2; the app kept a score-10 attempt under
`sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. Matched under `sn-n64-281 -G0 -mips3 -O2`.

The source change, and the measured result before and after (scores, the judge used):

From the score-10 source (`v = p->x + b + ((u8) a) + c;` in both arms, `b` declared before `a`), judged with
`fast_judge.py` under the SN profile:

| edit | score |
|---|---|
| none | 10 |
| operands written `((u8) a) + b` only | 25 |
| declarations swapped (`a` before `b`) only | 10 |
| both | 0 |

The rows were three register swaps between the `0xF` and `0x10` loads (`$v1`/`$a1`). Hypothesis (not checked in the
compiler source): the two pseudos tie in global.c's priority, so the declaration order (pseudo numbers) breaks the tie,
while the operand order decides which pseudo combine keeps as the first source of the add.

Folding the trailing `extra = var + extra;` statement into both arms' sums was also needed from the KMC best (25 -> 10
under SN with the split statement kept).

decomp-repair family `commuted_operand_declaration_swap` emits both edits as one child.

Failed experiments that would otherwise be repeated:

- All three bytes declared `u8`: 35. Declaring `c` first: no change. `v = c + v`: no change.
- `prove_chain.py --families all` from the score-10 source: 400 of 1222 children judged, none improved.

What is controlled evidence and what is one function:

One function. The 2x2 table above is controlled (same source, one edit at a time).
