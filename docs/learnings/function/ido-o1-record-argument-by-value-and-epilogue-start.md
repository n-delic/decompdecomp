---
title: An IDO -O1 boot thread, video modes passed by value, that also unblocked the next function
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 202-instruction N64 boot thread of a puzzle game (`ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`):
create threads, install one of three video modes by the console's TV type, then `while (1)`. After a week of small agents
the saved best was 2092: each mode copied to a frame buffer through a pointer (`*sp = MODE;`) and its first four words
passed (`f(sp->f0, sp->f4, sp->f8, sp->fC);`). Its frame had `$ra` at 0x1C where the target has it at 0x54, and every
buffer size tried (0x28 to 0x58) was no better.

What told it apart: the target copies 0x50 bytes to `$sp` itself (`or $t3, $sp, $zero`), then loads `$a3`, `$a2`, `$a1`, `$a0`
from 0xC..0x0($sp) right before the `jal`. Offset 0 of the frame is the outgoing argument area, so the copy is an
argument. The callee's matched C agreed: `bcopy(&arg0, .., 0x50)`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, the last confirmed by `setup.py try`), one edit after another from the saved best:
- the calls as `f(MODE);` with the callee's prototype to match: 2092 -> 839;
- the frame buffer and its pointer dropped: 839 -> 210;
- a second parameter the body never reads dropped: 210 -> 200;
- its two matched predecessors in front, for the dead epilogue (ido-infinite-loop-epilogue-alignment.md): 200 -> 0.

The next function of the file, a 120-instruction message loop, had been exact but for four nops before its dead epilogue
(400) in every session. It needed no C change: with this function matched, the three predecessors in front made it 0.

Where the file starts: the epilogue is 32-aligned from the object's start, so the start's address is the epilogue's address
mod 32. Both epilogues and the first predecessor are at 16 mod 32; the predecessors at 0 mod 32 are the wrong start here.

Library: decomp-repair rule `record_argument_by_value` makes the first two edits as one child (2092 -> 210), and
`unused_parameter_drop` the third. The last is the app's `predecessor_units` lane, which cannot join these files yet (an
earlier file declares the entry as data, `extern M2C_UNK f;`): on the repair list.

Failed experiments that would otherwise be repeated:

- Buffer sizes 0x28, 0x38, 0x40, 0x50 and 0x58 (2096 each), a record local instead of the pointer (2354), a record of
  0x48 bytes (3205), the globals' words passed without a copy (8990).
- `-g3` on the message loop (600), `for (;;)`, `default: break;` and a trailing `return;` (400 each): no spelling moves the nops.

What is controlled evidence and what is one function:

The edits are one function, each measured in turn. The start-address rule follows from the controlled alignment finding
and held for both functions here.
