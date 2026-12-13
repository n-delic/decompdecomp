---
title: A count started above the call in front of it takes a saved register (draw routine 65 -> 0)
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

The 1,537-instruction N64 draw routine of a PSX port described in
`sn64-psx-port-draw-routine-variable-webs.md`, saved best 65, judged with its own profile, SN64 GCC 2.7.2
`-G0 -mips3 -O2 -mgas -meb -mhard-float`. The last 13 rows: mode 3's two list counts swapped `$s2`/`$s3`, the third
texture loop's value and `(s16)i` swapped the same pair, and that loop's table load landed in `$a1` (target `$a0`).

The target's mode-3 count is in a saved register although its `li 1` comes after the call in front of it
(`jal func_800151C0` ... `addiu $s2, $zero, 1`). The earlier note's hypothesis ("the count is kept live across a call by
a shape not yet found") was right, and the shape is plain: the programmer wrote the start *above* the call.

- sched.c (`sched_analyze_1`) only adds the anti-dependence that keeps a pseudo's set from moving across a call when
  the pseudo crosses no call yet (`reg_n_calls_crossed[regno] == 0`). Written above the call, the count crosses it,
  gets a callee-saved register, and the first scheduler is then free to sink the `li` below the call. The assembly
  looks exactly as if the start had been written after the call.
- With the count crossing a call by itself, it no longer needs to share a variable with the last texture loop's value.
  That sharing was the cause of the `$a1` load: global.c's `expand_preferences` gives a temporary that dies copying into
  a variable that variable's preferences, and the count is copied into `$a1` for `func_8000F92C(list, count)`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge` (the app's judge), then `setup.py try` (recorded 0):

| edit | alone | with the others |
|---|---|---|
| (1) `count = 1;` written above `func_800151C0(...)`, beside `count2 = 0;` | 65 | |
| (2) the last texture loop's value in `t` (the other loops' variable), not `count` | 481 | (1)+(2): 30 |
| (3) mode 2's count in `count` (shared with mode 3's first count), not `count2` | 80 | (1)+(2)+(3): 0 |

(1)+(3) is 80 and (2)+(3) 526: only the three together match. A 151-variant grid over which variable holds each of the
six count/value webs (without (1)) bottoms out at the saved 65, which is why the earlier grids could not find it.

decomp-repair family `call_crossing_web_moves` offers (1) together with each web move into or out of the started
variable, and every pair of them, as single children: run on the saved best it proposes 48 children, and the judge
scores one of them 0 (others 30, 35, 50), so the library reaches the match in one step.

Failed experiments that would otherwise be repeated:

- Starting the count before the call as `count = 0; ... list[count++] = obj;` (cse folds it, the dead start is deleted:
  481, same as no start), or starting it above `i = 0;` / `count2 = 0;` (420, 425: the scheduler keeps it earlier).
- `count = D_801BE0F8[i];` before the guard (165: the load goes straight into the saved register), a separate
  `(s16)i` local per loop (125-365), passing `i`/`j` to an all-`s16` prototype (no change), reusing the unused
  parameter as the count (no change: the entry copy is dead).

What is controlled evidence and what is one function:

One function. The sched.c rule is read from the compiler source (`sched_analyze_1`); the `expand_preferences` reading is
from global.c and agrees with the `$a1`/`$a0` rows, not separately controlled.
