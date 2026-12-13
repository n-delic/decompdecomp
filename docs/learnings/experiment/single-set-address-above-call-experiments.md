---
title: Why a single-set address cannot stay above a call, and what the families reach instead (220 -> 145)
kind: experiment
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

The same N64 text-screen builder as finding/birthing-set-sinks-below-call.md (434 instructions, SN GCC 2.7.2, the
flags above). It sets `text = BUF` at the top, calls a function with six constant arguments, then fills the buffer in
loops. Much later it sets the same address again for two calls. In the target, early `text` is in `$s5` and its
`lui/addiu` sits above the call. The late copy is in `$s4`, which the record-table base also uses inside the line loop.
So the early and late addresses were two variables.

The source change, and the measured result before and after (scores, the judge used):

- `prove_chain --families all --max-judged 0` from the saved best (220, the merged `text`):
  - `run_weight_scope` wraps the seven dash stores in `do { } while (0)`: 200.
  - `statement_scope_weight` puts a triple `do { } while (0)` around the `result = 1` test: 145.
  - In the next step none of 2,002 children improved.
- The app recorded 145. Every remaining row is a register row: the merged `text` and the table base swap `$s4`/`$s5`,
  plus the `$s6`/`$s7` swap of the hoisted `' '` constant and the reload register.
- `alloc_roles.py` on the 145 source splits the merged pseudo's votes between `$s5` and `$s4`. That is the sign of two
  variables in the original.

Read in sched.c (2.7.2) and checked in this function's sched and sched2 dumps:

- `schedule_insn` raises every newly ready insn with `adjust_priority`. A `birthing_insn_p` set (a pseudo with
  `reg_n_sets == 1` that is live) gets `max_priority`, which is LAUNCH_PRIORITY because the insn just scheduled holds
  it.
- Every insn with no dependent in its block gets an anti-dependence on the block's tail. So a single-set address whose
  users are all after the call is boosted when the tail is scheduled, and it lands after the `jal`. This happens even
  when a jump ends the block right after the call: with a dead `if` on a constant address after the call, the score was
  435 and `text` was still below the call.
- local-alloc's REG_EQUIV (`update_equiv_regs`) needs the same `reg_n_sets == 1`. That REG_EQUIV doubles the live
  length, which is what gives early `text` the low priority that puts it in `$s5`. sched1 changes `reg_n_sets` only
  for insns it splits (`update_flow_info`). A second set therefore loses both the boost and the REG_EQUIV.
- sched2 cannot hoist the set back above the call. `sched_analyze_1` tests `call_used_regs[i]` with the loop index
  rather than `regno + i`, and `$zero` is call-used, so every hard-register set after a call depends on that call.
- Loop notes are barriers in sched1 and sched2 alike, and they are still in the RTL at sched2. A `do { } while (0)`
  that keeps `text` above the call also keeps the prologue saves above the argument loads. The target has the saves
  after the argument loads.

Failed experiments that would otherwise be repeated:

Each starts from the version with two separate variables (560; allocation right, `text` below the call), unless it says
otherwise.

- `do { call } while (0)`: 490. `do { D_8009B80C = 0; call } while (0)`: 490. `do { text = BUF; } while (0)`: 640.
- Dead `if` after the call:
  - On a load: 555.
  - On a constant address: 435.
  - On `D_8009B80C & 0x10` compared with 0x20: 850.
  - On `!(t & 0x20)`: 560. jump.c folds this one.
- `text = text;` anywhere: 560 (cse deletes it).
- `text` as a union with `long long`: 525. As the first or second member of a two-field struct: about 17,150.
- A local `register ... asm("$21")`: refused, because the judge rejects inline assembly.
- Every early use written as `BUF` with no `text` variable: 28,301.

What is controlled evidence and what is one function:

The scheduler, local-alloc and reload behaviour was read in the compiler source and checked in this function's dumps.
The scores are one function. No source shape is known yet that keeps a single-set, REG_EQUIV address above a call in
the same block without a loop note.
