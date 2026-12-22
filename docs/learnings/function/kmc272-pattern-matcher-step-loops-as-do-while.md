---
title: A step repeated by a while is a do-while; a forever loop's tail step goes to its head (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 101-instruction N64 recursive pattern matcher (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`). It takes two
pointers and returns a byte (the recursive calls never set `$a2`, and the recursive result is masked with
`andi 0xFF`): `u8 f(u8 *pat, u8 *str)`. m2c fell back to gotos-only mode (an irreducible flow graph), and the saved
best built on it stalled at 1640 with three parameters.

The source change, and the measured result before and after (scores, the judge used):

All scores are from fast_judge (the app's judge); the app recorded the final source as matched.

1. Rewritten from the assembly as structured C with two parameters and a `u8` return: 1640 -> 1580.
2. The space skip at the top of the outer loop: `pat++; for (;;) { while (*pat == ' ') { pat++; } ...; pat++; }`
   rewritten as `for (;;) { do { pat++; } while (*pat == ' '); ... }`: 1580 -> 895. In the target the `0x20` is
   hoisted to `$a3` in the slot of the branch before the loop, and both exits of the inner compare loop re-enter
   through `bnel ..., L; addiu $a0, $a0, 1`.
3. The compare loop: `str++; c = *pat; while (*str == c && *str != pat[1]) { str++; }` rewritten as
   `c = *pat; do { str++; } while (*str == c && *str != pat[1]);` (or with `*pat` in the test): 895 -> 0. The target's
   continue edge is `bnel $v1, $v0, L; addiu $a1, $a1, 1` and its exit falls through.

Why (read in the compiler's source): GCC 2.7.2's `expand_end_loop` (stmt.c) rolls a loop's leading conditional exit
to the bottom and jumps to it, unless the scan from the loop's start meets a label, a call or a `BLOCK_BEG`/`BLOCK_END`
note; `duplicate_loop_exit_test` (jump.c) then copies that test in front of the loop. So a `while` (and a
`for (;;) { if (!C) break; ... }`) compiles its test twice. A `do` has its test at the bottom already. A space loop
whose body opens with a declaration (`u8 ch = *pat;`) is not rolled either (1130), which is how the hoisted `0x20`
first showed up.

decomp-repair rules `loop_tail_step_head_do_while` (step 2) and `step_before_while_do_while` (step 3),
RetroReversing/decomp-repair#4274: from the 1580 rewrite they reach 895 and then 0.

Failed experiments that would otherwise be repeated:

- Goto loops for the space skip (675: no rolled copy, but loop.c no longer sees a loop and the `0x20` is not hoisted).
- The outer loop as a goto loop with the space skip as `for (;;) { if (*pat != ' ') break; pat++; }`: still rolled (1585).
- The compare loop as `for (;;) { u8 ch = *str; if (ch != c || ch == pat[1]) break; str++; }`, with the last test as
  `if (..) { str++; } else { break; }`, `if (..) { str++; continue; } break;`, or as a goto loop: all 360, the exit taken
  by `beql` instead of falling through. `while (*str == c) { if (*str == pat[1]) break; str++; }`: 870.
- The pinned library's `prove_chain --families all --max-judged 0` from 895: `loop_else_break` reaches 360, then none
  of 362 children improves.

What is controlled evidence and what is one function:

One function. The `expand_end_loop` and `duplicate_loop_exit_test` conditions are read from the gcc-2.7.2-kmc source
the app installs (a community reconstruction) and match what the dumps show: the `.rtl` dump already has the rolled test
with a jump to it, and the `.jump` dump has the space test's `0x20` twice (the copy).
