---
title: An IDO -O1 fault thread matched by frame pads, ++i, and its matched predecessors as context
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-20
---

What the function (or case) looked like and the exact compiler and flags:

A 672-instruction N64 fault-screen thread (`ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, a
puzzle game): print the faulting thread's registers through a debug-print stub, clear a 320x240 framebuffer in a
`do { } while` loop, then `while (1)` bounce three colour components, draw eight text lines and poll the controller.
The saved best (8888, a week of small agents) was m2c-shaped with dummy arrays steering the frame, and every frame
home after the first one was wrong. The target's homes: `i` 0x88C, a message 0x880, a message queue 0x868, a
`char[0x800]` buffer 0x68, scalars 0x60/0x5C/0x58/0x4C, two `u16` 0x4A/0x48, `OSContPad pad[4]` 0x30, the thread
context pointer 0x2C, with unused words at 0x884..0x88B, 0x64 and 0x50..0x57.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's judge (`fast_judge.py`, confirmed by `setup.py try`).
- Plain C from the target (libultra's `OSThread`/`__OSThreadContext`/`OSContPad`, locals declared highest home first
  with unused pads for the holes, float pool constants kept as the extern rodata symbols): 8888 -> 460. Float
  literals instead of the extern symbols judged 5455: IDO puts the function's literal pool after the *next*
  function's strings, which a one-function compile can't place.
- `do { ... i++; } while (i < N);` -> `do { ... } while (++i < N);` (the store fills the branch delay slot with no
  reload): 875 -> 400 alone. decomp-repair `do_while_pre_increment` already finds it.
- The button stores before the flag clear (`sp48 = sp4A = pad[0].button;` then `sp4C = 0;`): 460 -> 400; the
  library's `typed_member_slide` finds it.
- Left: four extra nops before the dead epilogue after the `while (1)` (the epilogue is 32-byte aligned in the
  object, ido-infinite-loop-epilogue-alignment.md). The function starts at 16 mod 32; its three predecessors are
  matched and contiguous, the first at 0 mod 32. Their matched C in front of the candidate (prototypes reconciled:
  m2c's `M2C_UNK print(M2C_UNK *, ...)` and the candidate's `void print();` written once without a prototype, a
  callee prototype that disagreed with its definition dropped) was byte-identical, accepted through
  `predecessor_context.verified`: 400 -> 0. One or two predecessors judged 700 (the wrong offset).

Ablations from the 400 source, one edit undone at a time: the three unused pads removed 461; the buffer as m2c's
`0x7F0` 415; one `OSContPad` instead of four 811 (its home moves and its read is a direct `lhu 0x30($sp)` instead of
`addiu; lhu 0(..)`); the context pointer assigned before the flag 420.

Frame layout measured with small probes (same compiler and flags): every declared local gets a home, top-down in
declaration order; a scalar takes its own size and alignment (`u16` after an `s32` at 0x2C sits at 0x2A, a `u8` then
at 0x29); an `f64` aligns to 8; an array or struct aligns to at least 4 (`u8 p[0x12]` under 0x34 lands at 0x20,
`T6` of six bytes under 0x24 at 0x1C). So a hole under a `u16` at 0x48 above a `u16` at 0x30 can't be padded (a pad
array ends 4-aligned, leaving 0x32): the lower local was an array (here `OSContPad pad[4]`).

Library and app changes this produced: decomp-repair `ido_sp_frame_gaps` (sorts `spXX` locals, pads the holes or
grows the lower local into an array; on an m2c-named version of the 400 source with the pads and sizes dropped,
812 -> 400, where the library's best chain stopped at 436), and the app's `predecessor_units` lane in the Deep
Permuter (the matched predecessors' C as context when the target ends in a dead epilogue; the 400 source -> 0).

Failed experiments that would otherwise be repeated:

Padding by guesswork from the saved best (dozens of agent compiles: `s32 dummy_pad` before or after one local, a
16-byte pad before the queue) never got more than one home right at a time: derive every home from the m2c names (or
the target's `addiu $aN, $sp, K`) and lay them out at once. No C spelling moves the epilogue nops.

What is controlled evidence and what is one function:

The layout rules are controlled (probes). The predecessor-context fix is one function, but the mechanism is the
alignment rule already recorded as controlled; it works whenever the matched contiguous predecessors reach a start
at 0 mod 32 within three functions (`predecessor_context.MAX_FUNCTIONS` is four including the entry).
