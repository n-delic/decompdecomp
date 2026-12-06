---
title: arm tail copies between ifs
kind: finding
compiler: SN GCC 2.8.1 -G0 -mips3 -O2
evidence: controlled
date: 2026-12-03
---

What the function (or case) looked like and the exact compiler and flags:

A 5,800-instruction N64 menu handler (one `void` function, a long `if`/`else if` chain of screen handlers, every arm
ending the function), SN GCC 2.8.1 `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. A matcher took it from
8780 to 5125 with four hand edits in control flow. Each is how the game's source laid out code that the compiler's
cross-jumping (jump2, after register allocation) later merges, so m2c's merged form and the game's per-arm form compile
to different register choices and block order.

The source change, and the measured result before and after (scores, the judge used):

Scores are the app's judge on the saved best (5125) with one edit reverted, then the family run alone (`prove_chain`,
one step):

- Statements after an `if`/`else` written at the end of each arm (`if (c) { A } else { B } S1; S2; S3;` ->
  `if (c) { A S1; S2; } else { B S1; S2; } S3;`; only the leading part of the run belongs to the arms): 5930 -> 5125.
  Family `chain_prefix_run_into_arms`, one child per run length 1..4.
- An arm that repeats the block's closing tail (`if (c1) { B; T } if (c2) { C } T`) folded into
  `if (c1) { B } else if (c2) { C } T`: 5695 -> 5125. Family `arm_tail_into_else_if`.
- A later copy of a five-line tail replaced by `goto L;` with the label in front of the earlier copy: 4885 -> the same
  5125 source (the family's exact child); another site of the same family went 4885 -> 3875 on the reverted source, which
  the saved best does not have yet. Family `later_tail_goto_earlier_copy`.
- `else if ((x != K) || (y != 0)) { rest } else { T; return; }` as `else if ((x == K) && (y == 0)) { T; return; } else { rest }`
  (De Morgan on each operand, arms swapped): 6020 -> 5125. Family `compound_test_arm_swap`.

Failed experiments that would otherwise be repeated:

The older arm and tail families (`tail_statement_into_arms`, `trailing_call_into_arms`, `shared_return_tail`,
`goto_target_to_first_site`, `goto_exit_tail_copy`, `else_if_arm_swap`, ...) proposed none of these children on the
reverted sources: they copy one statement or a run of calls, move a labelled tail to its first `goto`, or swap a test
that is one comparison. Edits taken alone in a different order can score worse than the parent, so the numbers above
are each against the final source, not a chain.

What is controlled evidence and what is one function:

Each edit is undone on a source the judge scored, and the library's family recovers the exact edit (text equal apart
from the label's name for the goto family) at the same score. That each edit helps is one function's measurement.
