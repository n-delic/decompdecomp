---
title: loop note ends cse block
kind: finding
compiler: SN GCC 2.8.1 -G0 -mips3 -O2 -mfp32 -fno-rerun-cse-after-loop
evidence: verified
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 383-instruction N64 HUD-marker draw, SN GCC 2.8.1 `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32`.
r/g/b/a are zeroed at the top; four `if (type == N)` arms set colours; one arm's sound override rotates
`r = g; g = b; b = 0xFF;`. The target keeps `move $s5, $s3` (g = b); ours lost it (105).

The source change, and the measured result before and after (scores, the judge used):

cse follows the jump into the arm (the type register is reused across the tests, so the target follows too) and
knows g and b are both 0, so `g = b` is a no-op it deletes. cse_end_of_basic_block stops at NOTE_INSN_LOOP_END
while loop.c has not run, so `do { r = g; } while (0); g = b;` puts the second copy in a block that knows nothing.
cse2 (the rerun after loop ignores loop notes) deletes it again: the function's profile needed
`-fno-rerun-cse-after-loop` too (an exact compiler_experiments trial, applied with suggest). 105 -> 0 (app judge).
decomp-repair `copy_chain_fence`.

Failed experiments that would otherwise be repeated:

Fences anywhere else in the arm (before r, after a) also kept the copy but moved the arm's stores (435-510); the
plain override without the seven `b = 0xFF` fences spilled b (1950); separate ifs instead of else-if reload the
type in every test (1605-7096); `-fno-cse-follow-jumps` reloads it too (1520).

What is controlled evidence and what is one function:

One function; under the new profile `prove_chain --families copy_chain_fence` from the 105 best reaches 0 in one step.
