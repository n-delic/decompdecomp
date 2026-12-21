---
title: A dead high-word load beside a word load four bytes on is one u64 global
kind: finding
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 73-instruction N64 scheduler handler (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) that records how long an
RDP task took: `elapsed = (u32) osGetTime() - start`. The target loads `%lo(HI)` into `$a0`, which nothing reads,
then `%lo(LO)` (four bytes on) into `$a1` and subtracts `$a1`. The saved best, from m2c's draft and earlier searches,
had `extern volatile s32 HI; extern s32 LO;` and `(void) HI; X = (u32) t - LO;`: the volatile read kept the dead
load, but the low word then reused `$a0` (three register rows, score 15).

The source change, and the measured result before and after (scores, the judge used):

`HI` is one 64-bit global (`extern u64 HI;`) and the low word is its truncation: `X = t - HI;`, or without
touching the declaration `X = (u32) t - (u32) *(u64 *) &HI;`. Under `-mgp32` a DImode read stays one insn until
reload, which allocates a register pair, and is split into two `lw`s after it: the high word's load is never
deleted as dead, and the low word gets the pair's second register (`$a1`). Every spelling tried was exact
(`fast_judge` 0, and the app's judge 0): `t - HI`, `(u32) t - (u32) HI`, `osGetTime() - HI`, and the cast read with
the search's `do { } while (0)` fence still in place. 15 -> 0, no other edit.

decomp-repair rule `u64_global_low_word` (PR #3996) writes the cast read from the `(void) HI;` + `X = A - LO;` shape
when the target loads `%lo(HI)` and `%lo(LO)` back to back.

Failed experiments that would otherwise be repeated:

None by hand. The search had reached 15 with `volatile` on the high word and a fence around the call; no spelling of
two 32-bit globals gives the pair's register for the low word.

What is controlled evidence and what is one function:

One function. The mechanism (DImode moves split after reload under `-mgp32`) is a hypothesis from the output, not
read in the compiler source.
