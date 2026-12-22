---
title: an uninitialised narrow var_a1 first read as f(var_a1) is the word parameter arg1, cast both ways (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's node-chain walk, 59 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's
profile, unchanged). It copies an object record's position (`0x24/0x28/0x2C` of the entry at `index * 0x38`) to the first
argument, then follows `next = lookup(next)` until it returns -1, adding each node's offset. The saved best (125) was the
m2c draft with an earlier search's `do { } while (0)` fence around the third load and a `__repair_operand` staging of the
third add. m2c had declared `s16 var_a1;` and never assigned it before `var_a1 = func_800CB2C0(var_a1);`. The only rows
left: ours copies the call's result with `move $a2, $v0` and keeps the walk in `$v0`/`$a2`. The target keeps it in `$a1`,
the incoming register, with `sll $a0, $a1, 16; sra` before every call and `sll $v0, $v0, 16; sra $a1, $v0, 16` after it.

The source change, and the measured result before and after (scores, the judge used):

The app's exact judge (`fast_judge.py`, then `compile_and_diff`, recorded as matched):
- the declaration dropped and the uninitialised local written as the parameter itself, cast both ways:
  `arg1 = (s16) func_800CB2C0((s16) arg1); if (arg1 != -1) { temp_v1 = arg1 * 0x38; ...`: 125 -> 0.
  The parameter stays `s32`. The callee keeps the draft's `s32 func_800CB2C0(s32)` prototype.

decomp-repair rule `uninit_register_local_param_chain` (#4075) writes this child for the chain-walk shape. Neither the pinned
v0.6.716 (prove_chain, all families, 400 of 1058 children judged) nor main at 0.6.1123 (132 `propose` children) offered it.
Request 1797902156-17ec asks for the engine capability that would rename an uninitialised `var_aN` in any shape.

Failed experiments that would otherwise be repeated:

From the saved best, one part at a time: the rename with no casts 1115; only the result cast 820; only the argument cast
300; keeping the local and initialising it, `var_a1 = arg1;`, 225; an `s16` parameter used as the loop variable 495.
The sibling chain walk's spelling (`u16 nodeId = arg1;`, `s16 func_800CB2C0(s16)`, `(s16) nodeId` reads), which is exact
for that sibling, was worse here. With the rename but without the fence it is 60; with the rename but without the
`__repair_operand` staging it is 25. The match keeps both.

What is controlled evidence and what is one function:

One function. Each score above is a controlled variant of the saved best, with only the named part changed.
