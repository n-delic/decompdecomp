---
title: An arm's pointer copy of a parameter that the arm's loop steps is the parameter itself, stepped in place (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: dead_param_inplace_reuse, pointer_local_reuse
---

What the function (or case) looked like and the exact compiler and flags:

A 28-instruction N64 block-entry counter, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (a twin of a matched block-length
helper). It reads the first byte; when it is 0xFF it counts 2-byte entries up to a zero pair, otherwise it counts the
bytes of a zero-terminated string. The target walks both in the parameter's own register: `lbu $a1, 0($a0); li $v0, 0xFF;
bne $a1, $v0; move $v1, $zero`, then `addiu $a0, $a0, 1` as the 0xFF arm's first instruction and `addiu $a0, $a0, 2` in
its loop; the other arm's step sits in the slot of its `beqz`. m2c wrote each arm a local copy, `var_a0 = arg0 + 1;` and
`var_a0_2 = arg0 + 1;`, and the 0xFF arm's loop steps its copy (`var_a0 += 2;`).

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, confirmed with `setup.py try`):
- From m2c's shape (1005): in the 0xFF arm only, `var_a0 = arg0 + 1;` as `arg0 += 1;`, every `var_a0` in that arm as
  `arg0`, and `var_a0`'s declaration dropped: 0. The other arm keeps its `var_a0_2 = arg0 + 1;` copy.
- A plain rewrite with the step written once before the `if` (`c = *p++;`, or `c = *p; p++;`): 365 (an extra `andi`
  of the byte and the step placed above the `bne`). The same with `p++;` at the head of each arm: 0, for `u8`, `s32` and
  `u32` alike.

`dead_param_inplace_reuse` is the rewrite, but it declines here: it wants the local written once (the loop steps it) and
the parameter named nowhere after the assignment (it is read again in the `else` arm, which the assignment does not
reach). Repair request 1797916726-7255 asks for both relaxations; 1797888924-f336 (a float local and a parameter dead in
one arm) is the same one.

Failed experiments that would otherwise be repeated:

- Both arms renamed to the parameter (each arm `arg0 += 1;`, m2c's loops kept): 1005; only the `else` arm: 1005.
- `arg0 += 1; var_a0 = arg0;` (stepping the parameter but keeping the copy): 655.
- `pointer_local_reuse` (the two arm copies merged into one local): 820. `prove_chain.py --families all` from the 365
  rewrites stops at 260 (`narrow_widening`).

What is controlled evidence and what is one function:

One function. Why the copy costs (a second pseudo for the walk, allocated apart from the argument register) is read from
the diff, not from the allocator dumps: a hypothesis.
