---
title: the walker copied from a parameter and a +K follower are one cursor in the source (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

A 19-instruction N64 leaf that clears two words in every 0x2C-byte record between two pointers, when either word equals an
id. Compiler `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. The target has `move $v1, $a1` and then `addiu $a1, $a1, 4`:
the parameter's register becomes the loop pass's `+4` cursor. m2c writes that cursor as a local of its own
(`var_a1 = arg1 + 4`) beside a copy of the parameter (`var_v1 = arg1`); ours then lacks the move (11 register rows).

Source change: step one cursor and read the second word off it (`*(s32 *)(w + 4)`), and step the parameter itself.
Measured with the app's judge: 155 -> 0.

Failed alternatives (each 155): only the follower folded, keeping the copy; only the copy dropped, keeping the follower;
a typed record walker copied from the parameter. Because each single edit ties, a greedy chain does not find it.
`-g` changes nothing here.

One function, not a controlled experiment. Repair request: follower fold plus `parameter_copy_drop` in one child.
