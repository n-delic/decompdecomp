---
title: a graphics task builder's boot size is end - start with the end's own name, not the next section's start
kind: function
compiler: sn-n64-272-0006 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 133-instruction N64 function that ends a frame's display list (`0xE9000000` full sync, `0xB8000000` end), tracks
the longest list, fills the frame's graphics `OSTask` (dram stack, boot, microcode chosen by a mode byte, data,
yield buffer) and posts a 20-byte message (type 8, frame buffer, reply queue, task) to the scheduler's queue. It is
the graphics side of the SDK sample whose audio frame handler is
`sn272-audio-frame-handler-reference-source.md`. The saved best was m2c's raw offsets tuned under build 0004: 2958
(2898 under 0006).

The source change, and the measured result before and after (scores, the judge used):

Rewritten from the target under 0006 (fast_judge, then the app's `suggest` recheck: exact):

| step | score |
|---|---|
| typed `OSTask` and message arrays, `T[gIndex].member` at every site, each command through its own `g = cursor++` | 2945 |
| the first block's task through one held pointer, the second block's index in a local, the message's queue store reading the global again | 1545 |
| the boot size as `(u32) bootTextEnd - (u32) bootTextStart` with the end's own name (a second symbol at the same address as the microcode data start) | 405 |
| `element_pointer_direct_index`, then `assignment_at_use` (prove_chain, under 0006) | 0 |

- The target materialises the address 0x80003010 twice (`lui/addiu` for the `subu`, again in the else arm's store).
  With one name GCC shares one register for both and the arm's two rows go missing; with two names at one address
  it cannot, since it does not know they are equal. Look for another symbol at the same address before tuning
  registers.
- 0004 scored every one of these steps far worse (5800, 4355, 3520): judge both builds.

Failed experiments that would otherwise be repeated:

- Reordering the held pointer and the index local, `base + index` spellings, an `s16` index: all 405.
- Holding the second block's task in a pointer too: 715-760.

What is controlled evidence and what is one function:

One function; each row judged separately.
