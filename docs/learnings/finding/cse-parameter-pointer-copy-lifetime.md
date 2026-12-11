---
title: CSE can replace a pointer copy with the incoming parameter for its first load
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

A 15-instruction N64 byte-comparison leaf copied the first argument from `$a0` to `$a2`, then loaded a byte through
`$a2` into `$a0`. The compilable seed copied an integer parameter into a pointer local and reused the parameter for
successive byte values. It scored 5. Its first load addressed through `$a0`. The remaining instructions agreed.

In the seed's RTL, the first load initially uses the pointer pseudo. The first CSE pass substitutes the incoming
parameter pseudo for that address. The reconstructed SN GCC 2.7.2 source explains the substitution in
`cse.c:make_regs_eqv`. An equivalent pseudo can become canonical if it lives longer than the existing canonical
pseudo and either starts before the extended basic block or lives beyond it.

The source change, and the measured result before and after (scores, the judge used):

- Seed, isolated linked judge. Score 5.
- Immediately before the shared return, keep a use of the pointer in a local `u32 high = (u32)pointer >> 31` and add
  `high >> 1` to the result. The addition is zero and produces no extra machine instructions. At CSE the pointer
  now lives beyond the first extended block, so the first load keeps its pointer pseudo. The combiner then folds
  the incoming argument copy into the pointer copy because the incoming pseudo has only that one use. The
  resulting pointer prefers `$a0` and the byte holder becomes `$a2`. Score 125.
- Before copying the incoming signed word into the pointer, insert
  `if ((u16)parameter == parameter) parameter = (u16)parameter;`. This assignment preserves the value whenever
  the guard is true. On its own the guard scores 5. With the late pointer use the same profile scores 0 in the
  isolated linked judge. Both edits are compiler scaffolding. Neither emits any extra instructions.

Failed experiments that would otherwise be repeated:

Nested array and packed bitfield lvalues, a byte-address temporary, alternate signed and unsigned byte loads,
`-fforce-addr`, `-fforce-mem`, scheduling switches, and alternate SN assemblers left the first-load mismatch or
regressed. Changing just the CSE quantity can expose a combiner decision. Inspect the argument copy in the
`.combine` dump and check the pointer and byte-holder preferences in `.greg` before trying more address spellings.

What is controlled evidence and what is one function:

The four score comparisons and the RTL trace are from the same function and profile. The CSE selection condition
is also visible in the reconstructed compiler source. A wider trigger for an automated repair remains unverified.
