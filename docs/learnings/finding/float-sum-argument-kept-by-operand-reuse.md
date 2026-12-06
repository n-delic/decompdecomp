---
title: float sum argument kept by operand reuse
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 29-instruction N64 slot handler (a jump-table slot cut out as a function of its own), KMC gcc 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2 -g` (the profile of all 11 matched neighbours; the project default without `-g`
leaves out the two `mfc1` delay `nop`s, 200). The target reads `$f0` and `$f2` before setting them (values the
dispatcher left there), adds them for one argument and passes `p->f78 + 1.5707963f` as the next:
`lwc1 $f4; add.s $f2,$f2,$f0; li.s $f0,K; add.s $f4,$f4,$f0; mfc1 $a1,$f2; mfc1 $a2,$f4`.
The saved best (`f32 x = unset_f2 + unset_f0; f32 y = M2C_FIELD(arg0, f32 *, 0x78) + 1.5707963f;`, then the call)
had `$f2`/`$f4` exchanged in 5 rows (25).

The source change, and the measured result before and after (scores, the judge used):

combine.c folds each single-use sum straight into its argument copy (`(set (reg:SF a1) (plus 74 73))`), so local-alloc
sees only the load and the constant: the load's pseudo takes `$f2` and global.c gives the dead operand `$f4`. Three
edits, each no better alone (fast_judge under the -g profile; every subset measured, 25 or worse):

```c
f32 unset_f0; f32 unset_f2; f32 x; f32 t;
t = M2C_FIELD(arg0, f32 *, 0x78);           /* the load staged first: sched1 keeps it above the sum */
do { x = unset_f2 + unset_f0; } while (0);  /* loop-depth weight: x is coloured before the load */
unset_f2 = t + 1.5707963f;                  /* the dead operand set before the call: use_crosses_set_p
                                               stops combine folding x into $a1 */
...
addOwnerSlotEntry(gPlayerActor, x, unset_f2, 1);
```

25 -> 0 under the -g profile (the app's `compiler_experiments` trial, applied with `suggest`). Writing the constant
into a local (`k = 1.5707963f;`) is neutral with all three and harmful without the staging (540). decomp-repair
`float_sum_operand_result_reuse` emits the three together, one child per dead operand.

Failed experiments that would otherwise be repeated:

- Statement and declaration orders of the four statements (all permutations): 25 or worse; combine erases them.
- `do { } while (0)` weights on the sum, the load or the constant alone, up to three deep: 25, 215, 220, 340.
- `register f32 a asm("$f2")`: the judge refuses inline asm.
- A double literal for the constant: the isolated judge worker exits ("multiple ROM overlays cover this address").

What is controlled evidence and what is one function:

One function. The combine rule (no fold when an operand is set between the sum and its use, combine.c
`can_combine_p`, `use_crosses_set_p`) is read in the compiler source; the allocation order is read from the
`-dl -dg` dumps (`passes.py`), not a controlled experiment.
