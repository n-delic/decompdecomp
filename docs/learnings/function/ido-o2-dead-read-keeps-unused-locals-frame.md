---
title: IDO -O2 gives unused locals frame room only while one array access survives, and an integer cast keeps symbol plus constant apart
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

The 24-instruction boot function of an N64 racing game: initialise, create the first thread, start it. The saved best
had every instruction right and a score of 2: the target's frame is 0x70 and ours 0x20, and no instruction touches the
0x50 bytes between the saved `$ra` (0x1c) and the top. The SDK demos' boot function has the same locals (`int i; char
*ap; u32 *argp; u32 argbuf[16];`, 76 bytes) for the argument parsing a release build compiles out.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, then the app's judge (0, matched):

1. 417 -> 2: `stack + 0x2000` as an argument is folded into the symbol (`%lo(stack + 0x2000)`); the target adds 0x2000
   in an instruction of its own. `(void *)((s32) stack + 0x2000)` keeps it. decomp-repair rule
   `unfolded_symbol_sum_cast` (its `asm_matches` guard asks the target for the separate addition).
2. 2 -> 0: one array element read by a statement that leaves no code. Exact: `if (argbuf[0]) { }` (as the first or the
   last statement), `argbuf[0] = argbuf[0];`, and `ap = (char *) argbuf; if (*ap) { }`, with the SDK's locals or with a
   single `u32 argbuf[20]`. decomp-repair `ido_dead_read_frame_array`.

The rule (measured here; the pass that decides it is a hypothesis, IDO has no source): at -O2 a function whose locals
are all in registers or unused gets no local area at all, whatever they are. Once one access to a local array is still
there when the frame is laid out, **every** declared local counts, scalars in registers included: `u32 argbuf[16]`
alone gives 0x60, with three scalars 0x70. So size the array as the room minus the other locals.

Failed experiments that would otherwise be repeated (frame stays 0x20, score 2):

- the locals declared and unused; `argp = argbuf;` never read; `i = argbuf[0];` or `i = *ap;` into an unused local; a
  bare `argbuf[0];`; a store `argbuf[0] = 0;` as the last statement;
- `if (0) { ... argbuf ... }`, `i = 0; if (i) { argbuf[0] = 1; }` (or a call taking `argbuf`), a loop to 0;
- a scalar instead of an array: `if (i) { }` gives only 0x28; `argp = (u32 *) &i;` 0x28 and a `sw`;
- a store at the start (`argbuf[0] = 0;`) sizes the frame but stays in the code (202); a read loop stays too (502).
