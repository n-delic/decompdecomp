---
title: A frame-start display list sets its cursor global, copies it, then writes stepped commands (1040 -> 0)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 44-instruction N64 function that opens a frame's display list: it points a cursor global at this frame's buffer, copies
the cursor to a second global and writes four two-word commands. The saved profile was the sibling build,
`sn-n64-272-0004` at `-O2`, and the saved best 1040. The target never loads the cursor. It stores it five times in a row
through one `lui` (`sw $a0, %lo(G)($a2); sw $a3, %lo(G)($a2); sw $t0, ...`), and builds the first three command words with
`lui; ori` pairs before anything else. m2c prints a pointer local per command, the words at byte offsets and the cursor
stores as a block at the end; earlier attempts moved the constants into locals and fenced them.

The source change, and the measured result before and after (scores, the judge used):

    G = buffers[frame];
    Mirror = G;
    { Cmd *g = G++; g->w0 = 0xBC000006; g->w1 = 0; }
    ... one block per command

Isolated judge, `-G0 -mips3 -O2 -mgas`; the app recorded 0 through a compiler trial:

| C | build 0004 | build 0006 |
| --- | --- | --- |
| m2c draft | 2840 | 3125 |
| saved best (constant locals, fences) | 1040 | 1100 |
| the C above | 1450 | 0 |
| `Mirror = G = buffers[frame];` | 1450 | 0 |
| `G = Mirror = buffers[frame];` | 2740 | 705 |
| the address in a local, both globals set from it | 1485 | 450 |
| `Mirror = G - 1;` after the first command | 1735 | 335 |

The hoisted constants and the row of cursor stores are the scheduler's work on plain macro-style commands. A run of stores
of consecutive cursor values in the target means one `G++` per command, whatever order the words are in.

Failed experiments that would otherwise be repeated:

- Constants in locals assigned first, `do { } while (0)` around the last of them, a local pointer to the cursor global,
  separate array elements for the five cursor stores: 1040 to 2840 under build 0004.
- The matching C at `-O1`: 2015 or more with either build. Under build 0004 it scores worse than the saved best, so the score there
  points away from the right source.

What is controlled evidence and what is one function:

One function; each row is a small change of the same source. No library family wrote the step from the draft
(`global_command_run` needs a run that starts from the cursor's own value); it is on the repair list.
