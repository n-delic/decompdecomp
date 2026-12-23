---
title: KMC -g: constant global stores keep the source order in the constant loads, not in the stores
kind: finding
compiler: gcc-2.7.2-kmc -O2 -g
evidence: observation
date: 2026-12-23
---

One function (an N64 game's memory layout setup, 78 instructions), `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.
Each arm of an `if` stores six constants to separate word globals. The target materialises the constants in
one order (the first, second, third and sixth statements' values, in registers) and emits the `sw`s in another.
The source order that matched is the order of the constant loads, not the order of the stores.

Measured with the app's judge: the same statements in the target's store order scored 1200; in load order, 0.
Sorting the statements by symbol address scored 500. The library's `store_run_order` (one move at a time) went
1200 -> 155 -> 140 -> 135 and stopped. The pool-size global stored in each arm (not through a local joined
after the `if`) was also needed (joined: 340).

To try first: order a run of constant stores by where the target loads each constant.
Not controlled: one function, no compiler source was read, so why the scheduler does this is unexplained.
