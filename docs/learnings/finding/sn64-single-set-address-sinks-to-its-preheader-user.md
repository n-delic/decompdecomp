---
title: A single-set address pseudo sinks below a call to its first in-block user; reload's spill register is the lowest unused one
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags: a 434-instruction N64 record-table screen
(SN64 GCC 2.7.2, the flags above): zero three counters, `text = BUF` (an address held in a saved register), clear a flag
global, call a sound routine with six constant arguments, then fill `text[0..0x81F]` with blanks (a reversed loop whose
preheader is `addiu $v0, text, 0x81F`), build 60 rows, and loop on the pad. The target keeps `lui/addiu` of `text` at
the top, before the call's constants. Every instruction matches at 145; only registers differ: `text`/the record base
in `$s4`/`$s5` the wrong way round, and the blank constant in `$s6` (target `$s7`) with the `mfhi` reload register in
`$s7` (target `$s6`).

Three rules read in the compiler's source (sn64-gcc-2.7.2-source), each matching what the dumps show:

1. `sched.c` `adjust_priority`/`birthing_insn_p`: a pseudo set exactly once and live at that point gets the priority of
   the insn just scheduled (`LAUNCH_PRIORITY`) the moment its last in-block dependent is scheduled, so it lands directly
   above that dependent. With `text` single-set, its first in-block user is the fill loop's preheader `addiu` after the
   `jal`, so the `la` sinks below the call (560). A second set of `text` keeps it at the top but loses local-alloc's
   `REG_EQUIV` (`reg_n_sets != 1`), whose doubled live length is what ranks `text` (6 refs / 474 = 0.025) below the
   record base (7 / 422 = 0.033): with two sets `text` takes `$s4` first (145).
2. `schedule_block`: when a block's last insn is not a call, jump or `USE`, insns with no in-block dependent go on the
   initial ready list with their own priority and are never boosted; when it is (a call at the tail), they all get an
   anti-dependence on it and are boosted when it is scheduled. `toplev.c` runs jump2 *after* sched2, so a label that
   splits sched1's block splits sched2's as well: in the target the saves of `$ra`, `$s7`, `$s6`, `$s4` and `$s0` sit
   after the call's constants, so no block boundary separates the `la` from the call at either scheduler.
   `sched_analyze_1` also makes a pseudo set after a call that crosses no call depend on it (it never moves above).
3. `reload1.c` `order_regs_for_reload` (MIPS defines no `REG_ALLOC_ORDER`): spill registers are the hard registers no
   allocated pseudo uses, in register-number order, then the least-used ones. The target's spill register `$s6` with the
   blank in `$s7` therefore means either `$s6` was free and global.c's pass 0 gave the blank `$s7` (only when `$s7` was
   already in `regs_used_so_far`), or a low-reference pseudo held `$s6` and reload evicted it (to a stack slot, or a
   `REG_EQUIV` constant substituted as an immediate, leaving no trace). In the candidate the `/600` high part (pseudo 422)
   takes `HI` in global.c and is evicted, and `$s7` is simply the lowest unused register.

The source change, and the measured result before and after (scores, the project judge): none improved on 145.
`prove_chain --families all --max-judged 0` on the saved 145 judged 2002 children, none better; from the single-set
form (the late `BUF` in its own variable, 560, where `$s4`/`$s5` are already the target's) the same run goes
560 -> 145 by `pointer_local_reuse` and stops (1992 children).

Failed experiments that would otherwise be repeated: constant locals for the loop bounds and thresholds (`ten`, `n = 60`,
`w = 0x20`, `a = 12`: 560 to 1863; cse propagates them), the blank fill on `BUF` instead of `text` (560, identical
output), a second `text = BUF` before or after the copy loop or the row loop (810 to 960), a separate variable for the
second time block (1465) and for the inner blank loop's counter (590).

What is controlled evidence and what is one function: one function. Rules 1 to 3 are read in the source and agree with
the `-da` dumps (`.sched` order, `.lreg` refs/live, `.greg` "Spilling reg 23"); the two possible causes in rule 3 are
hypotheses, and which source shape keeps a single-set address above a call is unsolved.
