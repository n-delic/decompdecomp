---
title: A pointer local passed to a call, set after the call with the address written in the argument (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 270-instruction N64 car integration step (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own
profile): a record's position summed from a dozen force vectors, a four-wheel scan that sets a flag, and a
four-wheel loop that, when the flag is set, rotates each wheel's force through `mulMat3Vec3(&force[i], &rot[i],
mat)` and adds the rotated vector (otherwise the raw one) through a pointer local. The target keeps that pointer in
`$s0` and the record pointer in `$s1` (`move $s1, $a0` in the prologue).

The source change, and the measured result before and after (scores, the judge used):

The saved best (m2c's `M2C_FIELD` draft with goto loops) was 2525; the library's chain reached 485 by splitting the
record pointer into two pseudos, which the target does not have. A typed rewrite from the target (a `Car` record of
`Vec3` members, two `for` loops, the first with `break`, a `u8` flag) was 1770 with every instruction right. Then,
judged with the app's judge (`fast_judge.py`, confirmed by `compile_and_diff`):

| edit | alone | together |
| :-- | --: | --: |
| `avg = (v70.z + v7C.z) * 0.5f;` moved above the `pos.z = v58.z + v64.z;` store | 735 | |
| `v = &car->rot[i]; f(&car->force[i], v, mat);` written `f(&car->force[i], &car->rot[i], mat); v = &car->rot[i];` | 820 | 0 |

explain_regs.py before the call edit: the record pointer 137 refs / 227 live, priority 4.22, allocated first into
`$s0`; the arm pointer 12 refs / 17 live, 2.12, into `$s1`. With the address in the call the arm pointer is set
after the argument registers are loaded and no longer lives across the `&force[i]` computation, and it takes `$s0`
(hypothesis for the mechanism: priority and conflicts not re-read after the change, only the result).
On the m2c draft the same edit alone is 2525 -> 1850. decomp-repair rule `pointer_argument_local_after_call`
(#4341). The swap of the average is on the repair list: statement_slide and independent_statement_swap do not move a
statement past a store to another member of the same record.

Failed experiments that would otherwise be repeated:

- A `do { } while (0)` around the three adds through the arm pointer (loop weight for it): 1530; two of them: 1400.
- The call edit on the library's 485 chain source: 555 (that source's tail copy of the record pointer fights it).
- Earlier agents: `for` loops with separate cursor pointers 4403, with `i * 4` offsets 3313 (frame 0x38 with
  `$s7`/`$fp`); profile probe under `-O1 -fschedule-insns -fschedule-insns2`: 5749.

What is controlled evidence and what is one function:

One function. The rule's child from the 735 source is the matched source; the other numbers are single judgements.
