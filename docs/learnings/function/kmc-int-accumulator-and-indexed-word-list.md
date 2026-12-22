---
title: An s16 call result sign-extended before the add is an int accumulator; a parameter word list walked by index puts loop.c's pointer copy after the hoisted invariant (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: parameter_copy_drop, narrow_widening
---

What the function (or case) looked like and the exact compiler and flags:

An 89-instruction menu routine in an N64 racing game (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's
profile). It takes a y position and two zero-terminated lists of text ids (the second may be NULL). It draws each entry
centred at a width picked from two flags, advancing y by an `s16` callee's result, with 10 extra rows before the second
list. The autopilot's m2c draft had the y parameter and its accumulators typed `s16`, both loops as m2c pointer walks
(`p = arg; do { f(*(s32 *)p ..); p += 4; } while (*(s32 *)p != 0);`), and saved best 460. The library had no improving
child for it (pinned 0.6.716 and the current 0.6.1128 slot build alike: 1,169 children judged from 460).

The source change, and the measured result before and after (scores, the judge used):

App judge, through `fast_judge.py` and confirmed with `compile_and_diff`:
1. The target sign-extends the `s16` callee's result before the add (`jal <advance>; sll $v0,$v0,16; ...;
   sra $v0,$v0,16; addu $s1,$s1,$v0`) and truncates y only where it is passed (`sll $a1,$s1,16; sra $a1,$a1,16` before the
   draw call). The accumulators are `int`: with an `s16` accumulator combine drops the extension, because the sum is
   truncated anyway. Accumulators `s32` with `(s16) y` at the call arguments: 460 -> 360. The entry has `move $s1,$a0`
   with no extension, so the parameter is `s32` as well: 360 -> 105. Each part alone is worse: the parameter alone 505,
   the accumulators without the casts 960.
2. m2c's copy of the parameter dropped, so the parameter itself is the accumulator (library `parameter_copy_drop`, found
   by `prove_chain`): 105 -> 60. This fixed the prologue's argument-copy order.
3. Only two order rows were left: the second loop's preheader had `move $s0,$s3` (the pointer copy) before
   `sll $s2,$s2,16` (the width's shift, hoisted by loop.c, "moved to" in `-dL`), where the target has the shift first.
   sched1 launches the shift early because its pseudo is set once (`birthing_insn_p`), so with a user pointer copied in
   the same block it lands last. Written as an index, `i = 0; do { f(arg2[i], w); g(.., (s16) y, arg2[i]); i++; y += h(); }
   while (arg2[i] != 0);`, loop.c makes the pointer as a reduced giv and inserts its initial copy after the movables:
   60 -> 0. Indexing the first loop the same way (`arg1[j]`) also gives 0.

Failed experiments that would otherwise be repeated:

- A clean rewrite (`while (*p)` loops, a ternary for the width, the second list's y as `y += 10`): 1000. The width
  selection must stay m2c's two-branch form, and the second loop's accumulator must be its own local.
- Spelling the width as `s32` with `(s16)` at the call, or without the cast: no change (60).
- Moving `p = arg2` above the `y + 10` or above the guard: 245 to 440. Walking `arg2` itself as the pointer: 230.
  Reusing the first loop's pointer variable: no change.

What is controlled evidence and what is one function:

One function. The two rules (an `s16` call result extended before an `addu` means an `int` accumulator; an index walk
orders loop.c's giv init after the hoisted invariants, where a user pointer copy sits before them) follow from GCC
2.7.2's combine, loop.c and sched.c as read in the dumps (`passes.py --save`), not from a controlled sweep. Repair
requests 1797912568-fb39 (the widening of the parameter's copy web with casts at the call arguments, one child) and
1797912568-2e76 (a zero-terminated word walk over a parameter copy written as an index) are on the repair list. A JSON
rule can't express either today: both need a name rewritten throughout, and the second also needs a fresh local.
