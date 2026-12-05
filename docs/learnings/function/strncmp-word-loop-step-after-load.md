---
title: strncmp word loop step after load
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game's libc `strncmp` (86 instructions): a byte loop until both pointers are word-aligned, a word loop that
compares four bytes at a time, and a byte loop for the tail. The saved best (adapted from another game's matched
strncmp) scored 180 under the project's `-O2` and 60 under KMC gcc 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O1`, the level
seven of its nine matched neighbours use. The only rows left at `-O1`: the target's word loop is
`lw $v1,0($a0); addiu $a0,$a0,4; lw $t1,0($a1)`, ours loaded both words before stepping either pointer.

The source change, and the measured result before and after (scores, the judge used):

`w1 = *(u32 *)s1; w2 = *(u32 *)s2; s1 += 4; s2 += 4;` written as
`w1 = *(u32 *)s1; s1 += 4; w2 = *(u32 *)s2; s2 += 4;`: 60 -> 0 (fast_judge at `-O1`, then a `compiler_experiments`
trial, EXACT, applied with `suggest`). At `-O1` the order of the statements is the order of the instructions here
(hypothesis: no second scheduling pass moves the add).

Failed experiments that would otherwise be repeated:

None at `-O1`; at `-O2` the same source stays at 180 (23 earlier compiles by other agents).

Why the permuter missed it: the saved best wrote five statements on one line and kept `#ifdef PORT` lines. With the
directives present the library proposed only `temporary_hoist` children (families with `directives: false` are
skipped), and the line-based slides (`statement_slide`, `statement_interleave`) never see statements that share a
line. decomp-repair `pointer_step_after_load` (directives allowed, statements read by their `;`) proposes the move.

What is controlled evidence and what is one function:

One function; the `-O1` level is shared by the neighbouring libc functions in this game.
