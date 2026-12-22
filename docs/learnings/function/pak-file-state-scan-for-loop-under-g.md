---
title: A 16-entry controller pak file state scan: a `for` over the record array, under -g
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 47-instruction function: it initialises the pak, then in a loop calls `osPfsFileState` for each of 16 file numbers,
clears the entry with a `memset` on an error and clears the status when the error is "invalid". The function's profile
was -O2; most of its matched neighbours use -O2 -g, and the target keeps the `nop` after `bnez $v0` and after the
last `jal`, and `jr $ra; nop`, which -g leaves.

The source change (all scores from the app's judge):

- m2c's draft (guarded `do`/`while`, a `s32 *` cursor stepped `+= 8` beside the counter, the counter's step written in
  both arms): 1075 under -O2, 755 under -O2 -g.
- A plain `for (i = 0; i < 16; i++)` over a 32-byte record array, `&files[i]` at both calls, the status global assigned
  straight from the call: 460 under -O2, 0 under -O2 -g on the first judge.

From the draft the same result comes in three generated steps (decomp-repair rules `step_shared_by_both_arms`,
`counted_do_while_step_for`, `loop_cursor_element_at_head`): 755 -> 540 -> 450 -> 0.

What is controlled evidence and what is one function:

The three-step chain was measured step by step on this one function; `prove_chain.py` limited to those three families
reaches 0 from the draft.

Failed experiments that would otherwise be repeated:

Under -O2 no source tried reaches 0 (the typed version stays at 460). Under -g the direct assignment of each call's
result to the global, alone, changes nothing (755). A `for` loop that still steps a cursor scores 1045.
