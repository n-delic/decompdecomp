---
title: IDO register and stack rows left by a local the source never had, or by a callee's wrong return type
kind: finding
compiler: IDO 5.3 and 7.1 -O2 -mips2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
Nine functions of one N64 game (51 to 389 instructions), `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`,
six of them exact under ido-5.3 and three under ido-7.1. Each had every
instruction right and only register, stack or order rows left, after hundreds of declaration orders and types. The
causes below were read off `ido-5.3-listing/cc -c -O2 .. -Wo,-zdbug:5 -Wo,-l,order.L` (each live range's priority,
forbidden registers and blocks; the `isvar M` rows are the frame homes, compiler temporaries included).

The source change, and the measured result before and after (scores, the judge used):

- **The constant comes first in `beq $a2(-1), $v0`** where ours has `beq $v0, $a2`: the other operand is an expression
  uopt keeps (a common subexpression), not a variable. `idx = T[n];` dropped and `T[n]` written at every use: 5 -> 0
  (family `single_use_inline` does it in one step). No spelling of the comparison itself moves it.
- **A value in `$v0` that the target has in `$v1` at the start of a block after a call:** the call returns a value nobody
  reads. `memset` declared `void *`, not `void`: 55 -> 0 (rule `unused_result_callee_pointer`).
- **Spill slots 4 or 8 bytes low and the frame too small, or right only with an unused local:** one compiler temporary is
  missing. `count += f(..)` with `f` returning `s16` (the game's boolean) takes one more than with `s32`: 22 -> 0 (rule
  `accumulated_call_result_callee_s16`).
- **Two saved registers swapped, a loop with `next = cur + h; .. cur = next;`:** no `next`. `cur + h` at each use and
  `cur += h` at the end: 1450 -> 0 and, with a second invented local (`left` for `x -= ..`) gone, 19 -> 0.
- **Two saved registers swapped, two pointers never live together:** one variable. A buffer pointer from the function's
  first half shared with the record pointer of its last loops: 133 -> 8, then 0 with the index first in the address sum.
  Likewise a row pointer of one loop used again as the next loop's source pointer: 55 -> 0.
- **A loaded pointer in `$v0`, the target in `$v1`, and the next loop's `addiu $v0, $sp, K` above the test:** the local is
  tested once and the member read again after it, `mo = p->mo; if (mo && p->mo->f == K) p->mo->g = 0;`: 260 -> 0.
- **`lui` of a condition's second operand in the first test's load delay, the first block's `addiu` in the branch slot:** the
  second half of `A && B` is on a source line of its own: 120 -> 0 (rule `ido_and_condition_line_split`).

Failed experiments that would otherwise be repeated:
Declaration orders (435 on one function), casts and operand order in the comparison, `for`/`while` forms and
inner-block locals with the invented local still there: all invariant. `-g3`, `-mips1` and `-mips3` were worse.

What is controlled evidence and what is one function:
Each line is one or two functions, before and after in the app's judge with only that edit. That a constant goes
first beside a common subexpression also fits the matched functions of the game that were read for it. The explanation of
the extra temporary is read from the listing's homes, not from uopt's code.
