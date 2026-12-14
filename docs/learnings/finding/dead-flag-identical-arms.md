---
title: an argument register written on one path only: a dead flag kept by an identical-arm guard
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 51-instruction N64 function (SN GCC 2.8.1, `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`) ORs three
globals into a flag (`$v1`), stores 1 to a byte global when it is set, and otherwise ORs two more globals into a second
flag in `$a0` before storing 0; then it calls a function whose first instruction overwrites `$a0`. On the set path
nothing writes `$a0` (it jumps straight to the shared `jal`), so the call's argument register is whatever the earlier
call left. The saved best (420) used one `flag` for both tests and passed it, `func(flag)`.

The source change, and the measured result before and after (scores, the judge used):

Three edits that only pay off together (fast_judge, then the app's `compile_and_diff`: 420 -> 0):
1. the callee is `void f(void)` and called `f();` (it never reads `$a0`);
2. the first OR chain gets its own local, so it is allocated apart from the second flag (`$v1`);
3. the else arm's final store becomes `if (flag != 0) { G = 0; } else { G = 0; }`.

Why, from GCC 2.8.1's own passes: a pseudo read on a path that never sets it is live at the function's entry
(flow.c), and global.c records a conflict between everything live at entry and the incoming argument registers, so
an uninitialised `f(flag)` can never get `$a0` (it went to `$s1`, 428). The flag must instead have no reader at all
after reload: the identical-arm guard keeps it alive through flow and register allocation, then jump2 (the pass that
cross-jumps, `jump_optimize (insns, 1, 1, 0)`) merges the equal arms and deletes the branch, leaving the flag's `$a0`
writes with no reader. A debug print compiled out of one arm leaves exactly such a guard. The `$a0` writes on one
path only, with a shared call after, are the signature.

Each edit alone: void callee 463, identical arms 475, no separate first local 230. decomp-repair
`dead_flag_identical_arms` proposes the combined child (and the one without the separate local).

Failed experiments that would otherwise be repeated:

An uninitialised `flag` in every spelling (function scope, block scope, an inline helper returning it, a `goto` to
the call, a statement expression, `union`/`struct`/`u8`/`s16`/`s64` types): 378-1203, all with the flag in a saved
register. A K&R `f()` on the set path and `f(flag)` on the other: the calls don't cross-jump (jump.c compares
`CALL_INSN_FUNCTION_USAGE`), 440. Passing an empty struct on the set path gives the `$a0` USE with no set but adds
the MIPS small-struct shift `sll $a0, $a0, 0` (160). Other SN 2.7.2 and KMC profiles were worse (180-1600).

What is controlled evidence and what is one function:

One function; the pass reasoning was read in the gcc-2.8.1 source (flow.c, global.c, jump.c find_cross_jump) and
each edit's score measured alone and combined.
