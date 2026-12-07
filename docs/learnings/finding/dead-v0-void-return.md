---
title: dead v0 void return
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags: a 133-instruction N64 search loop (eight
slots, a box-overlap test per slot, stores into the slot it finds) built by KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32
-O2 -g`. The draft returned the slot (`void *`, `return e;` inside, `return NULL;` after). The target's loop-closing
branch is a plain `bnez` whose delay slot is `andi $v0, $a3, 0xFFFF`, a copy of the loop head's first instruction
(the head's label sits after it), and the fall-through goes straight to the epilogue: `$v0` is dead at the exit.

The source change, and the measured result before and after (scores, the judge used): the same body as `void`
with `return;` in place of `return e;` and no trailing `return NULL;` scored 0; with `void *` and the returns it
scored 275 (annulled `bnel`, `move $v0, ...` at each exit). With the draft's other differences fixed (row-array
struct, load order) the single return-type edit was the last 200 -> 0 step. The inverse of `nonvoid_no_return`
(`void` with `$v0` live at the exit): library family `dead_v0_void_return`.

Failed experiments that would otherwise be repeated: `s32` with no return (`break` instead of `return e;`) stays at
200: it keeps `$v0` live, so the slot is an annulled `bnel` copy. `prove_chain.py --flags=-g` added `-g` to a profile
that was already scored differently and returned 29k scores for sources that judge 200 with `--replace-flags`; use
`fast_judge.py --replace-flags` for -g probing.

What is controlled evidence and what is one function: one function; the asm signature (non-likely branch, slot writes
`$v0` as a copy of the instruction before the target label, fall-through reaches `jr $ra` without touching `$v0`) is
the generalisable part.
