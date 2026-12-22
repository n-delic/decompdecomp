---
title: An address-taken f32 that m2c split into a slot name, and an in-place abs, are one variable and a ternary (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 63-instruction N64 leaf, `f32 f(f32 x, f32 *iptr)`, the C library's `modff` (round through `+ 8388608.0f - 8388608.0f`,
step back by 1.0f, absolute value, fix up by 1.0f, sign-dependent store and return), KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2`. The target keeps the integer part `t` in a stack slot: `swc1 $f2, 0($sp)` in branch delay
slots and `lwc1` reloads at each join, so `t` is an address-taken local (`(void)&t;`): cse drops the reloads inside a block,
not across joins. m2c's draft named the register and the slot separately:

```c
sp0_1 = temp_fv1;
temp_fv1 = sp0_1;
if (var_ft0 < temp_fv1) { sp0_1 = temp_fv1 - 1.0f; }
temp_fv1 = sp0_1;
if (!(temp_fv1 > 0.0f)) { temp_fv1 = -temp_fv1; }
```

The source change, and the measured result before and after (scores, the judge used):

One variable, and the absolute value as a ternary (scores from the app's judge-worker, `fast_judge.py`, then the app):

```c
if (var_ft0 < temp_fv1) { temp_fv1 = temp_fv1 - 1.0f; }
temp_fv1 = (temp_fv1 > 0.0f) ? temp_fv1 : -temp_fv1;
```

| edit | score |
| --- | --- |
| saved best (m2c draft) | 440 |
| slot round trip collapsed alone | 715 |
| abs as a ternary alone | 515 |
| both | 0 (matched in the app) |

The draft's other leftovers (`ret` with a `do { } while (0)` arm, the first abs written as a block, `t = t;`, unused locals)
changed nothing. A plain rewrite from the target (two locals `ax`, `t`, `(void)&t;`, ternary abs, direct returns) was exact at
the first compile. decomp-repair rule `slot_round_trip_float_abs_ternary` (#4163) offers both edits as one child.

Failed experiments that would otherwise be repeated:

- Address-taking the slot name instead (`(void)&sp0_1;`): 1520; both names address-taken: 1130; renaming `sp0_1` to `temp_fv1`
  everywhere (copies kept): 815.
- An earlier agent's `volatile f32 t` forms: 1880-2690 (volatile reloads at every use; the target reuses the register inside
  a block).
- decomp-repair 0.6.1128: 102 children of the saved best and 5,684 two-step grandchildren, none below 440.

What is controlled evidence and what is one function:

One function. The two-edit interaction (each alone worse) is measured; why the `if` form of the abs differs from the ternary
under an address-taken variable was not traced in the dumps (hypothesis: the ternary is expanded as a conditional move into a
new pseudo, so the store back to the slot is one insn after the join).
