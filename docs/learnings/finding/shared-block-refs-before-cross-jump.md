---
title: shared block refs before cross jump
kind: finding
compiler: SN GCC 2.8.1 -G0 -mips3 -O2 -mfp64
evidence: verified
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 2337-instruction N64 name classifier, SN GCC 2.8.1 `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`:
461 `strCompare(name, "...")` calls; a match jumps to one of a few store blocks (`*kind = 0; *flag = 1;`). The
target keeps the two out-parameters in $s1/$s2 and two string addresses compared twice in $s3/$s4; m2c's source
(|| chains into a `block_N:` label, && chains with `else goto block_N`) had them reversed (125).

The source change, and the measured result before and after (scores, the judge used):

global.c orders allocnos by `floor_log2(refs) * refs / live_length` (integer, times 10000). With one shared store
block the parameters had 8 and 3 references over 2114 and 4070 insns (113, 7) and ranked below the strings (3 refs
over 42 and 112 insns: 714, 267). Written as one else-if arm per name with its own copy of the stores, the copies
are separate references at allocation time; jump2 cross-jumps the identical tails after reload and threads
`bnez next; j S` into `beqz S`, so the code is unchanged and the parameters have 134 and 65 references. All nine
chains at once: 125 -> 0 (app judge); one chain alone (23/18 refs) left the ranks unchanged. decomp-repair
`shared_arm_duplicate`.

Failed experiments that would otherwise be repeated:

`do { } while (0)` weight on the stores fixed arg1 only (195); string literals for the twice-compared names compiled
identically; a duplication that dropped a `(u8 *)"..."` literal compare lost a call (1780: check the call count).

What is controlled evidence and what is one function:

One function; `prove_chain --families shared_arm_duplicate` from the 125 best reaches 0 in one step.
