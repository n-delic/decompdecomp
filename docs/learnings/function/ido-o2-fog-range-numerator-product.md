---
title: IDO -O2 fog-range numerator is a product, (500 - min) * 256, not 128000 - min * 256
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 54-instruction N64 setter (IDO 5.3; the project's default profile is `-O1 -mips1`) that clamps two values to 0..1000, keeps
them apart, and stores them with the fog multiplier and offset, `128000 / (max - min)` and a second quotient. m2c writes the
second numerator as `(min * -0x100) + 0x1F400`. The near-match kept at 165 had 13 register rows and one missing `move $at, $t6`
between the first division's overflow check and its `mflo`: the shared 128000 was in `$v1` where the target has `$t6`, and every
later temporary was one name round.

The source change, and the measured result before and after (scores, the judge used):

The numerator written as the SDK's fog-position macro has it: `((500 - min) * 256) / (max - min)`. The instructions of the
numerator stay `negu; sll 8; addu`. `fast_judge.py`, then `suggest` with the profile (saved for this function only):

- kept near-match 165 -> 0 with that edit alone; the difference `max - min` in a local or written twice is the same code;
- m2c draft 2045 -> 990 with that edit -> 0 with the library's `parameter_copy_drop`.

decomp-repair rule `scaled_difference_numerator_factored` (#4265) writes it, for any hex constant ending in `00`.

The instruction set decides too: the target has `bnel` and `bgezl`, so it is `-mips2`. The brief's "Neighbours use -O2" line
offered `-O2 -mips1`, where the exact C scores 965 and the m2c draft 3105.

Failed experiments that would otherwise be repeated:

- `128000 + (-min * 256)` with the difference inline instead of in a local: 165, unchanged.
- The saved best under `-O1` (2370) set the second argument to 0: a wrong program, not a start.

What is controlled evidence and what is one function:

One function; the scores above are single edits under one profile. Hypothesis (IDO has no source here): the plain sum shows
uopt the constant 128000 twice, so it becomes a register candidate of uopt's (`$v1`); from the product the second 128000 only
appears later, and the code generator shares it in its own temporary.
