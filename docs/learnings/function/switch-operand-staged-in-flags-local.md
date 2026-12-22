---
title: switch operand staged in the flags local (GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 138-instruction N64 updater that reads a
flags word into a local, tests it (`flags & 0x40`, `else if (flags & 0x80)`), and in each arm adds a speed to an angle
and then switches on the flags field. The target loads the flags field before the speed (`lw $v0, 0($s0); lw $v1, 8($s0);
lw $a0, 4($s0)`); ours loaded the speed first.

The source change, and the measured result before and after (scores, the judge used): in each arm,
`switch (p->flags & 7)` became `flags = p->flags & 7; switch (flags)`. App judge: saved best 320 under `-O2`, 160 with
`-g` added, 0 with `-g` and both arms staged (one arm alone 80; without `-g` the change leaves 160). Repair:
decomp-repair `switch_operand_staged_local`.

Failed experiments that would otherwise be repeated: `+=` for the update, the two statements on one line, a typed
record, `speed + angle`, a `volatile` speed: all 160 or worse under `-g`. Assigning the mask to `flags` above the
update: 845 or worse.

What is controlled evidence and what is one function: one function.
