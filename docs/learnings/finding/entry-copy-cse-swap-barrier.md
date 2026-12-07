---
title: a first-statement copy of the last parameter is swapped by cse; a dead store before it keeps it apart
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001), -G0 -mips3 -O1
evidence: verified
date: 2026-12-06
---

What the function looked like: an N64 display-list emitter (171 instructions) whose target starts `addu $t2, $a3, $zero`,
uses `$a3` itself in the early packet arithmetic (clobbering it) and `$t2` in a sign test at the end. A twin
(`emitTextureRectDl`) matched with `yCopy = y;` as its first statement, `y` its second parameter.

The source change, and the measured result (the project judge): with the twin's shape (fence on the second cursor load,
`(*base += 8) - 8`, the split negation, a separate cursor base for the last packet) and `yCopy = arg3;` first, the score was
300: the dumps show cse turning `(set 82 (reg 75))` after `(set 75 $a3)` into `82 = $a3; 75 = 82`, so the parameter and its copy
change places and local-alloc gives `$a3` to the cursor base. Moving the copy below `__base = &gfxCursor` avoided the swap but the
scheduler then left the move after the `lui/addiu` (60). `var_a2 = 0;` (a local assigned again before it is read) as the
first statement, before `yCopy = arg3;`, matched (0): any real insn between the parameter's entry copy and the local copy
stops the swap, and flow deletes the dead store afterwards. `temp_v0_3 = 0;` and `temp_v0_4 = 0;` matched too. The twin never
needed it because its copied parameter (`a1`) is followed by the entry copies of `a2` and `a3`.

Hypothesis, not checked in the compiler source: the swap is cse_insn's register-copy exchange with the previous insn.

Failed experiments that would otherwise be repeated: `do { yCopy = arg3; } while (0);` (still swapped), the copy as a
declaration initialiser (swapped), an empty block after it, declaring `yCopy` earlier (pseudo numbers do not decide it), reversing
which reads take the copy (cse merges them back).

Library: `entry_copy_cse_barrier` (decomp-repair) emits the barrier before an existing first-statement copy of the last
parameter, and the late-reads copy with and without the barrier.

What is controlled evidence and what is one function: one function, with the RTL dumps (`passes.py --save`) showing the swap.
