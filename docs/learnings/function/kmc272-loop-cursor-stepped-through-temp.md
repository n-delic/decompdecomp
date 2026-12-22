---
title: a loop cursor m2c steps through a temporary (temp_s0 beside var_s0) was one variable stepped in place (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: an 87-instruction N64 helper that rounds a decimal digit string up (a carry loop
that skips a `.` and turns `9`s into `0`s, and a second loop that trims trailing `0`s). m2c wrote each loop's cursor
as a temporary named for the same saved register as the cursor, stepped back from it:
`temp_s0 = var_s0 - (*var_s0 == 0x2E); ... *temp_s0 = 0x30; ... var_s0 = temp_s0 - 1; continue;`. The target keeps the
cursor in `$s0` throughout (`subu $s0,$s0,$v0; lbu $v0,($s0)`); ours put the temporary in `$v1` and moved the loop's
hoisted `0x30`/`0x31` literals to other registers with it (13 register rows, nothing else).

The source change, and the measured result before and after (the app's judge, `fast_judge.py`):
- one cursor stepped in place in both loops, `var_s0 -= (*var_s0 == 0x2E); ... var_s0 -= 1;`, every `temp_s0` read as
  `var_s0`: 65 -> 20 (first loop alone 50, second alone 35);
- the `do { var_s1[-1] = 0x31; } while (0);` fence left by an earlier search: the app's own local repair rewrote it
  (a label with `if (0) goto`), and `explicit_loop_backedge` reaches 0 from the 20 too: 20 -> 0.

Two pseudos for one cursor cost one register: the temporary is a fresh pseudo per iteration, block-local to the loop
body, so local-alloc gives it a call-clobbered register and the saved one stays with the cursor across the back edge.
m2c's names (`temp_sN` beside `var_sN`) say they were one register in the target: read them as one variable first.

Failed experiments that would otherwise be repeated: the saved best sat at 65 for days with local constants for
`0x30`/`0x31` suggested in its notes; the constants' registers follow from the cursor's, so nothing there moved.
decomp-repair `consumed_value_reuse` is this rewrite but skips sites inside loops, locals the block assigns again
and pointer locals (repair list 1797898566-2f6a).

What is controlled evidence and what is one function: one function, both loops measured alone and together.
