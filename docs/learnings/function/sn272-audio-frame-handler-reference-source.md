---
title: an audio frame handler is the SDK sample's source, with every task and buffer read through its global index
kind: function
compiler: sn-n64-272-0006 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 194-instruction N64 function an audio thread calls once per retrace: it reads the AI length register, starts the DMA of
the buffer two frames back, posts the last task, works out how many samples the next frame needs, calls `alAudioFrame`
and fills an audio `OSTask`. That is the frame handler of the audio manager in the N64 SDK's sample programs, with a
sample count per buffer in a global `s16` array. The saved best was m2c's shape tuned under build 0004: 2550, and 2470
under 0006; existing repairs took it to 1820.

The source change, and the measured result before and after (scores, the judge used):

Written again from the sample's structure it was 1160 at the first compile under 0006, and 0 after three edits (app's
judge): the message and the task written as `T[G].member` at each site, with no pointer to the record (120), the message's
stores in the order next, task, type (100), and the task's flags and boot address stored right after its type, as the
sample does (0).

From the 1820 source, no edit pays off alone:

| edit | score |
|---|---|
| none | 1820 |
| A: the call result that reused the index local gets its own local | 2725 |
| B: the held element pointers written `T1[i]`, `T2[i]` at every site | 1845 |
| Z: `t = E; *p = (s16) t; if ((u32) (s16) t < N)` as `*p = E; if (*p < N)` | 2120 |
| H: `u16` symbols at word + 2 under a mask, read as the whole words, together with Z | 1820 |
| A + B | 2105 |
| A + B + Z | 1065 |
| A + B + H + Z | 645 |
| + void, no arguments for a `(void)` callee, the two records indexed, stores in order, arrays declared as records | 0 |

One m2c spelling put back into the exact source: a word temporary for the stored sum 2590, the held element pointers
1620, the halfword reads 420, a pointer to the task 170, the task array cast from `char[]` 115, a pointer to the
command list entry 60.

- `sh $v1; sll $v1,16; sra $v1,16; sltu` is the element read back after the store, not a cast temporary.
- `lhu` of a word's low half (`X + 2`) is a whole-word read narrowed by a mask or a halfword store: declare the word.

decomp-repair: rule `narrow_store_temp_reread` for Z; `temporary_hoist` makes the boot address's order.

Failed experiments that would otherwise be repeated:

- Tuning registers on the held-pointer source: all 214 children of the library's families gave 1800 at best.
- One pointer local to the message record (`msg = &T[G]; msg->next = 0; ...`), with the task still through a pointer:
  550 in one store order and 1265 in the others.

What is controlled evidence and what is one function:

One function; each row was judged separately.
