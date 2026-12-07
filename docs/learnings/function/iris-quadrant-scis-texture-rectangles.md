---
title: An iris-fade display list 37702 -> 0, gbi macros and the call before the cursor command
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 697-instruction N64 display-list builder (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, the function's own
profile; no profile change) that draws a screen-transition iris: a pipe sync and six render-state commands, a
prim colour from a fade byte, a `gSPDisplayList` read from a node a lookup returns, then four quadrants, each a
`gSPDisplayList` of a texture entry another lookup returns, `gDPPipeSync`, `gSPScisTextureRectangle` (the `E4`, `E1`,
`F1` words, `MAX((s16) x, 0)` clamps and `(s16) xl * (s16) dsdx >> 7` corrections) and `gDPPipeSync`. Half the
width and height (`/ 2`, signed), `dsdx = 0x10000 / w`, `dtdy = 0xC000 / h`, then both `* 4` in place. The saved best
was the m2c draft at 37702 with the cursor split into a dozen pointer temporaries.

The source change, and the measured result before and after (scores, `fast_judge.py`, then the app's
`compile_and_diff`):

1. Written fresh from the target with the SDK's macros on one global `Gfx *` cursor (local copies of
   `gSPScisTextureRectangle`, `gImmp1`, raw two-word commands for the render state), positions as locals
   `x = gIrisX * 4; y = gIrisY * 4;`, the second quadrant `x += w;` (no reload: the target keeps it in `$s2`), the third
   `x = gIrisX * 4; y = gIrisY * 4 + h;` (reloaded in the target), the fourth `x += w;`: 37702 -> 21965.
2. Each lookup's result into a local before the command, `entry = (TexEntry *) getPendingFreeEntry(0x1E000130);
   gSPDisplayList(gDlWritePtr++, entry->dl - 0x80000000);`, all four at once: 21965 -> 0. With the call inside the
   macro, C evaluates `gDlWritePtr++` first, so the cursor is loaded before the call and lives across it in a saved
   register; the target reads the cursor after the call returns.

Failed experiments that would otherwise be repeated: none; the two steps were the whole run.

What is controlled evidence and what is one function: one function, both steps judged in the app's judge-worker and
the match recorded by the app. Step 2 is decomp-repair `cursor_call_result_local` (the four hoists as one child, then
each alone). Step 1 (an m2c draft of `gSPScisTextureRectangle` back to the macro) has no library family yet.
