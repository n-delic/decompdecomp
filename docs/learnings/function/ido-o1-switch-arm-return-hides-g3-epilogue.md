---
title: IDO -O1, a switch arm's `return` in the saved best stands in for the -g3 epilogue (10 -> 0)
kind: function
compiler: ido-7.1 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -g3
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- A 51-instruction colour setter in an N64 overlay: three `s16` locals set by `switch (arg0)` with three cases, then nine
  byte stores to globals. Saved best 10 after 78 attempts under
  `ido-7.1 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`.
- The one row left was a branch target: `case 3` ended in `return;`, and the target branches to the stores after the
  switch, as the other cases do.
- The obvious correction, `break;`, scored worse (120). The target ends `sb ...($at); jr $ra; addiu $sp`, and without the
  early return the assembler moved the last `sb` into the delay slot (`addiu $sp; jr $ra; sb`).

The source change, and the measured result before and after (scores, the judge used):

| case 3 ends with | without `-g3` | with `-g3` |
|---|---|---|
| `return;` | 10 | 10 |
| `break;` | 120 | **0** |

App's judge (`fast_judge.py`), and the 0 as an exact `compiler_experiments` trial applied to this function only.

- The wrong `return;` was a scoring trick: its branch makes the epilogue a block of its own, so the store stays above
  `jr`. `-g3` keeps the store there by itself.
- The tell: a store to a global or through a pointer (not to the stack), then `jr $ra`, then `addiu $sp` in the slot, and
  no branch to the epilogue. Under `-O1 -mips1` try `-g3` before any spelling. It is a hint, not proof: 12 matched functions
  of three other games have that ending at `-O1 -mips1` without `-g3`.
- Neither edit moves the score alone, so a search that only keeps improvements stops at 10. decomp-repair's rule
  `switch_arm_return_break` proposes the `break;`; it reaches 0 from the saved best once the profile has `-g3`.

Failed experiments that would otherwise be repeated:

- Without `-g3`, with `break;`, all 120: `return;` (once or twice) or a label as the last statement, `goto end; end:;`, `if (0) return;`,
  an empty `if`, `while (0)` or `switch (0)` at the end, the stores in `if (1)`, `do { } while (0)`, `while (1) { ...; break; }`
  or `while (1) { ...; return; }`, a `default: break;`, the last global `volatile`, an `s32` return type.
- Chained stores (`a = b = c = v;`): 2610 (each link narrows the value again).
- `-Wb,-O0`, `-Olimit 5000`, `-Wa,-noreorder`: still 120; `-framepointer` 3620; `-g1`, `-g2` 3730 (they drop the level);
  `-mips2` 1920; ido-5.3 gives the same 120.

What is controlled evidence and what is one function:

- The four-cell table is one function. In the isolated judge a second open function of the same game (12 instructions,
  saved at 120 under its own settings) was exact as saved under `-O1 -mips1 -g3`, and 270 under `-O1 -mips1`.
- Why the assembler keeps the store (that debug line entries stop it moving code past `jr`) is a hypothesis, not read in
  its source.
