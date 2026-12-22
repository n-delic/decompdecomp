---
title: IDO -O1 audio filter parameter setter: a null guard on both typed copies of the parameter (541 -> 0)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 101-instruction N64 audio filter `setParam` (IDO 5.3 `-O1 -mips1 -G 0`), libultra's envelope mixer one with a null
guard the game added: `(void *filter, s32 paramID, void *param)`, a `switch` on the id (add update, reset, start, set
source, default), three arms calling `f->source->setParam(f->source, ...)` when there is a source. Under -O1 the
parameter is copied to two stack locals, `ALFilter *f = filter; ALEnvMixer *e = filter;`. The target's entry tests one
register twice: `sw $t6, 0x2c($sp); beqz $t6, RET; sw $t6, 0x28($sp); bnez $t6, BODY; nop; RET: b; move $v0, $zero`.
The saved best (541) had one test, `if (arg0 == NULL)`, and a `register` local for the source object, which took `$s0`
and pushed the switch value to `$s1`. A hundred earlier attempts tuned the saved registers and the order of the copies.

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py`, confirmed by `compile_and_diff` (matched, linked bytes identical).

| edit | alone | cumulative |
|---|---|---|
| the guard tests both copies, `if (!f \|\| !e) return 0;` | 359 | 359 |
| the copy whose home is higher (`0x2c`) assigned first | 542 | 357 |
| the source object read in place, `if (*f != NULL) { ((T *) *f)->fn((T *) *f, ...); }`, three arms | 437 | 35 |
| the now unused `register` local's declaration dropped | - | 0 |

decomp-repair: rules `ido_two_copies_null_guard` and `tested_callback_object_reread` (#4048), then the existing
`unused_scalar_local` and `allocation_lever`: 541 -> 359 -> 37 -> 2 -> 0. Before the rules no child of 288 improved on
541.

Failed experiments that would otherwise be repeated:

- `if (f == NULL || e == NULL)`: 570 with everything else right; the first comparison is materialised
  (`sltiu $t7, $t6, 1; bnez $t7`). `if (!(f != NULL && e != NULL))`: 310 (`sltu $t7, $zero, $t6`). `!(f && e)` is exact,
  like `!f || !e`.
- A `register` copy of the switch value: 1115-1163 (the frame grows). Without the `register` keyword on the object's
  local: 1002. The object loaded once above the `switch`: 2701.

What is controlled evidence and what is one function:

Controlled on this function, everything else exact: only the spelling of the null tests changed between 0, 310 and 570,
so under this IDO's `||`/`&&` a pointer compared with `NULL` is a value and `!p` is a branch. One function: that a
`beqz` and a `bnez` on one register at the entry mean a guard on two copies of a parameter; the test repeats because
ugen forwards the parameter's register to both stores.
