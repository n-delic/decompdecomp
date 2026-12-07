---
title: camera update o1 rewrite and call result split
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
evidence: observation
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 1733-instruction N64 racer camera/editor update (a two-state switch: setup, then pad-driven yaw/pitch/distance,
eye and look-at smoothing with inline `sqrtf`, an up-vector matrix block shared with a matched sibling, finish-line
spawning and part-cycling tables). Saved best 66865, built at -O2 by earlier searches. Its neighbours were built with
KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O1`: no scheduler, so the instruction order is the source order.

The source change, and the measured result before and after (scores, the judge used):

A plain rewrite from the assembly (typed `Obj`/`Car`/`Cam`/pad records, a `switch` on the state, the sibling's matrix
block copied) judged 4780 at -O1 (`fast_judge --replace-flags`). Then, each measured with the same judge:
- a one-byte struct offset and `eye = sin(..) * d;` as its own statement before `eye = eye - ...`: 2745;
- the first distance's differences in their own locals: 1480;
- the second `sqrtf` result in its own local (not the variable later blocks reuse): 1215;
- `if (mode != 5) f(0x10); else f(0x11);` (a call in each arm) instead of a selected argument: KMC's jump.c turns any
  `x = c ? K1 : K2` into a store-flag sequence, and cross-jumping merges the two calls into the target's `beq; li; li;
  jal`: 200 (library: `call_into_arms`);
- `eyeX = __sinf(..); eyeX = eyeX * D;` for both eye coordinates: 130. flow.c counts references before combine
  merges the copy, so each variable gains two references and global.c ranks it above the distance (hypothesis read
  from the `.flow` and `.greg` dumps: refs 7 -> 9). decomp-repair `call_result_local_product`;
- the `else if` arm's shared tail written out instead of a `goto` into it: 0 (library: `goto_shared_tail`).
Applied with a `compiler_experiments` trial and `suggest`: the function's profile is now -O1.

Failed experiments that would otherwise be repeated:

`u8`/`u16`/`s16` types for the selected argument, `snd = 0x11; if (..) snd = 0x10;` and the ternary all stay
branch-free (1215). `do { } while (0)` around the car index's assignment to raise its priority: 3090. Splitting
`eyeY` or the button blocks' spelling changes no live length (cse folds them before flow).

What is controlled evidence and what is one function:

One function. `prove_chain` from the 1215 state with every family reached 45 (call_into_arms, goto_shared_tail,
local_web_split) and stalled; with `call_result_local_product` it reaches 0.
