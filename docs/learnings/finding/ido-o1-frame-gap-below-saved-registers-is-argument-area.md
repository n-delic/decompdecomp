---
title: IDO -O1, unused frame bytes below the saved registers are the outgoing argument area, sized by a call ugen dropped
kind: finding
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

- A 548-instruction N64 game-flow loop (`for (;;) switch (state)`), one `s16` local, `$s0` and `$ra` saved. Under the
  right flags (`-g3 -O1 -mips1`) only four `s` rows were left: the target's frame is 0x48 with `$ra` at 0x3C, `$s0` at
  0x38 and the local at 0x46; ours was 0x28 with `$ra` 0x1C, `$s0` 0x18, the local 0x26. The 0x20 extra bytes lie
  BELOW the saved registers and no instruction touches them.

The source change, and the measured result before and after (scores, the judge used):

| Source | Score (fast_judge, then the app) |
|---|---|
| saved best under `-O1 -mips1` | 134 |
| same C under `-g3 -O1 -mips1` | 14 |
| `s32 pad[8];` before or after the local, at function scope, in the loop's block or in a case block | 4 / 9 |
| `if (0) osSyncPrintf("", 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11);` (12 argument words) at the top | 0 |

- IDO's frame is, from the bottom: the outgoing argument area (at least 0x10), then the saved registers, then the locals.
  A pad is a local, so it always lands ABOVE `$ra`. Bytes below the saved registers can only be argument space: the front
  end sizes it from every call it sees, before ugen drops a call under a false constant. 0x20 more bytes = 8 more argument
  words = a 12-word call.
- Applied per function as an exact `compiler_experiments` trial plus `suggest`; the app records it matched.

What is controlled evidence and what is one function:

- One function. The call's name, arguments and place cannot be read from the target: a debug print switched off by a
  constant is a guess at the source (this game has others: ido-o1-ra-saved-without-a-call-is-a-dead-call.md), and only its
  argument count is evidence. Treat the call as scaffolding and say so in the function's note.
- Rule of thumb that is controlled by IDO's layout: compare `$ra`'s offset with the frame size. Locals sit between `$ra`
  and the top; a gap under the saved registers is never a local.

Repair: on the repair list (1797944077-f4ff): it needs the frame offsets of ours and the target's to pick the word count,
which a JSON rule cannot read.
