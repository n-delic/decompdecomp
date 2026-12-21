---
title: a call right after a loop's back branches takes no arguments, though $a0 and $a1 hold some
kind: finding
compiler: sn-n64-272-0004 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 35-instruction N64 thread entry that waits on a message queue for ever, under the function's own profile
(`sn-n64-272-0004 -G0 -mips3 -O2 -mgas -meb -mhard-float`). The end of its loop:

```
bne   $v0, $s1, .Lhead        # kind != 3
addiu $a0, $s2, %lo(queue)    #   slot: the loop head's first argument
beqz  $s3, .Lhead2            # not running
addiu $a1, $sp, 0x10          #   slot: the loop head's second argument
lhu   $v0, %lo(count)($s0)
addiu $v0, $v0, 1
jal   handler
sh    $v0, %lo(count)($s0)
```

m2c wrote `handler(&queue, &msg)`, since both registers hold a value at the `jal`. They are stale: each slot was
filled from the loop head the branch goes back to, and nothing between the last branch and the `jal` sets an argument
register. The call was `handler();`. With the arguments written, the compiler has to set `$a0` again on the fall-through
path, or scheduling and the hoisted constants' saved registers move to avoid it.

The rule to read by: a register set only in a back branch's delay slot is an argument of the call at the loop's head, not
of the call after the branch.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, the 0 confirmed by the app's judge. Arguments dropped, and m2c's goto ladder written as the loop it was,
`while (1) { recv(); if (msg == 3) { if (run) { ... } } }`:

| source | with the arguments | without |
|---|---|---|
| saved best (two goto loops, a fence, `if (!run) break; else`) | 165 | 140 |
| nested `if`s in one `while (1)` | 845 | 0 |
| nested `do { } while` for the two tests | 295 | 0 |

Neither edit shows its worth alone: the plain loop looks 680 worse than the saved best until the arguments go. Fix the
call first, then the loops.

decomp-repair: rule `call_no_argument_registers_set` drops the arguments (165 -> 140, one child); from there the existing
`single_use_inline` (45) and `explicit_loop_backedge` (0) finish it. `call_arity_from_registers` declines a call with no
argument register set at all.

Failed experiments that would otherwise be repeated:

- `if (msg == 3 && run)` in one condition: exact under build 0006, 1293 under 0004, which computes it as `xori; sltiu;
  and`. `do { } while (msg != 3 || !run);` is the same (0 and 1533). Use nested `if`s (or `continue`s) for 0004.
- Backward `goto`s for the whole loop: 1533 under both builds.
- With the arguments kept, build 0006 (145) looks like the right compiler and is not needed.

What is controlled evidence and what is one function:

The table is one function, each cell judged with only the call changed. That reorg filled the slots from the loop head
is read from the target's instructions, not from a dump of the target.
