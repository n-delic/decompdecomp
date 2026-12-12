---
title: A single-set address sinks below a call; a second set of the same variable keeps it up
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game's text-screen builder (434 instructions, SN GCC 2.7.2, the flags above). It loads a buffer address into a
local at the top (`text = BUF;`), calls a function with six constant arguments, then fills the buffer in loops. Much
later it loads the same address into another local (`msg = BUF;`) for two calls. In the target, `lui/addiu $s5,BUF` sits
before the call's argument loads. Plain C puts it after the `jal`.

Read in the compiler source (sched.c `birthing_insn_p`, `adjust_priority`, `schedule_insn`): before reload, the set of a
pseudo whose `reg_n_sets` is 1 is "birthing". When its last in-block user is scheduled, the set is raised to
LAUNCH_PRIORITY, so sched1 places it right before that user. Here that user is the strength-reduced fill loop's
preheader (`text + 0x81f`), which comes after the call. A loop note (`do { call } while (0)`) works too, but as a
barrier, and in sched2 it also holds the prologue saves and the global store before the arguments. In the target the
saves come after the arguments.

The source change, and the measured result before and after (scores, the judge used):

Edits, scored with fast_judge and then recorded by the app with `compile_and_diff`:
- saved best, with the `do { call } while (0)` scope: 490
- write the later `msg = BUF; ... msg` as `text = BUF; ... text`, which gives `text` two sets: 640 with the scope, **220
  without it**. Every instruction is in place; only registers differ.
- a round trip through a fresh local (`p = text;` after the fill, `text = p;` before the next loop): 380, plus two
  moves.

The decomp-repair family `constant_address_local_merge` (decomp-repair#3136) emits the merge, and the merge with the
one-shot scopes unwrapped, as children. From the saved best its unwrap child scores 220.

Also read in local-alloc.c `update_equiv_regs`: a pseudo set once to a constant gets REG_EQUIV and its live length is
doubled, which lowers its global-allocation priority (here 6 refs / 474 against 8 refs / 251 after a second set). So a
second set moves the address from `$s5` to an earlier saved register, and the target looks like a single-set address that
still stayed above the call. The source shape that does that is not known yet.

Failed experiments that would otherwise be repeated:

- `text = BUF;` again anywhere (cse deletes it): 560 at best; `text = (char *)LINES;`, `text = msg;`, `msg = text;`
  anywhere: 560 at best.
- `-fno-schedule-insns` for the function: about 11,100.
- Every order of the six last digit stores (720), random orders of the two time blocks (1,500), every declaration order:
  the s6/s7 swap of the hoisted `' '` constant and the reload register never moves.
- The store or the `text` set inside the call's arguments or inside the `do {} while (0)` scope: 520-1840.

What is controlled evidence and what is one function:

The scheduler and local-alloc behaviour was read in the compiler source and checked in this function's sched and lreg
dumps. The scores are one function.
