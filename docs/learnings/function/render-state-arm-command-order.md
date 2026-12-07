---
title: render state arm command order
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281 -G0 -mips3 -O2)
evidence: controlled
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 461-instruction N64 render-state setter, SN GCC 2.8.1 (`sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300
-mhard-float -mfp64`): twelve `if (state == K)` / `else if` arms, each `if (!(mask & bit)) { mask = state; ... }`
emitting five or six Gbi commands through the global `gDisplayListPtr++` (PipeSync, Texture, DisplayList,
SetCombine, SetRenderMode, SetTexturePersp). The saved best was an m2c draft at 34840.

The source change, and the measured result before and after (scores, the judge used):

A plain rewrite with the SDK macros (constant words read from the target) scored 9150 in the app's judge. The
command order per arm is in the target's store offsets: four arms (8, 0x80, 0x200, 0x400) emit SetTexturePersp
before SetRenderMode, the rest after. That order also decides which arm tails jump2 cross-jumps (the target shares
three tails between arms), so each wrong arm cost far more than two stores. Swapping each arm alone: 7080, 5310,
8290, 6450; all four: 0. decomp-repair `gbi_command_swap` (0.6.650) offers one swap of neighbouring macros on one
cursor per child; `prove_chain --families gbi_command_swap` goes 9150 -> 5310 -> 3240 -> 2230 -> 0.
Two arms test another mask bit than their own state (0x40 tests 4, 0x400 tests 0x100): original, kept.

Failed experiments that would otherwise be repeated:

Earlier agents tuned the m2c draft (store-order rewrites with shared tails and early returns: 50030; cursor
copies: worse). With `prove_chain --families all` from the 9150 source the chain takes scope-weight scaffolding
(`run_weight_scope`, 4270) instead of the swaps, because larger single-step gains come first.

What is controlled evidence and what is one function:

One function; each swap was judged alone and together, so the per-arm effect is measured.
