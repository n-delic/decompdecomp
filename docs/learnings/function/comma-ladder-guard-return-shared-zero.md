---
title: m2c's comma-set result in an || guard, and a shared failure return kept inside the inner guard
kind: function
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 28-instruction N64 sound-slot lookup,
gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`. The target keeps the failure `return 0` between the inner range test and
the success code (`bnez; sll; j end; move $v0, $zero`), and the outer "system off" test branches into that run.

The source change, and the measured result before and after (scores, the judge used): m2c's draft scored 330 in the
app's judge. Two edits, each still 330 alone, give 0:

1. `if ((A) || (v = 0, (B))) { .. return v; } return v;` as `if (!(A) && (v = 0, !(B))) { return v; } { .. }`.
2. `if (i >= n) { goto block_4; } .. } block_4: return 0;` as `if (i >= n) { block_4: return 0; } .. } goto block_4;`
   (family `goto_return_block_into_guard`).

decomp-repair rule `comma_ladder_guard_return` (PR 4528) offers both as one child.

Failed experiments that would otherwise be repeated: a goto-free rewrite (guard clauses, `if (i < n) { ..; return 1; }
return 0;`) also scores 330; from that source the existing `exit_run_outline` family reaches 0 in one step.

What is controlled evidence and what is one function: one function; the block placement explanation is from the
judge's rows, not from reading the compiler's source.
