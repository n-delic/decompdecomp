---
title: kmc save loader guard arm layout and loop literal local
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 179-instruction N64 controller-pak save loader
(KMC gcc 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`): a file-state call, a size test, a "create the file" path that returns,
a read path with a wait loop, a retry back to the read, and a 200-frame message loop. The saved best (an m2c draft the
search had tuned) scored 2460, almost all of it block order: m2c put the create path (`if (size != 0x2300) goto block_3;`)
at the end of the read path, and wrote the message loop's arm as `{ loop; lock(); goto block_21; } lock();
block_3: ...`. The target's `beq` jumps over the create path, which sits right after the size test, and the message loop
exits with `beqz exit; nop; j top` over a "lock and retry create" arm.

The source change, and the measured result before and after (scores, the judge used), each scored with the app's judge
(`fast_judge.py`) and the last one by the app (`compile_and_diff`):
1. The create path written in the guard's arm, `if (size != 0x2300) { create: ...; return r; }`, with `goto create;`
   where it was: 2460 -> 985 (decomp-repair rule `goto_return_block_into_guard`).
2. The message loop's arm as an if/else: `if (f(1)) { ...; loop; } else { lock(); goto create; } lock();`:
   985 -> 220 (2130 alone from the saved best; rule `shared_tail_call_else_arm`). KMC gcc 2.7.2 lays blocks out in source
   order, so both edits are about which run follows which branch.
3. The last rows were `li $s0, 1` set before the wait loop in the target (in `unlock`'s delay slot) and used by
   both `G1 = 1;` after the loop and `G2 = 1;` further on. A local set to 1 before the `do { } while`
   and stored to both: 220 -> 0 (rule `loop_exit_literal_pair_local`). The same register later holds the message loop's
   counter (reusing the counter variable for the 1 is also exact).

Failed experiments that would otherwise be repeated: the store of 1 moved inside the wait loop's exit arm
(`while (1) { ...; if (f()) { G = 1; break; } }`, and a comma form in the condition) makes loop.c hoist the constant
before the loop, but the second store then loads its own `li` (265). Only the first store through the local, function or
block scoped: 205. prove_chain `--families all --max-judged 0` found none of the three steps (from the saved best it
stopped at 2360 after `dead_backedge_label`; from 220 none of 1200 children improved).

What is controlled evidence and what is one function: one function; each step was scored alone and in combination as
above, and the three rules reproduce the chain from the saved best child by child (985, 220, 0). The layout reading is
from the target's branches; the literal-local reading (a user variable set in the preheader stays one pseudo across the
loop, where cse only shares a literal inside one extended basic block) is a hypothesis.
