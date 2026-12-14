---
title: SN 2.8.1 bit-field setter: the clear store written in each arm (store, then reload of the field)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

An 18-instruction N64 leaf of a bowling game sets a two- or one-bit field in a word at `0xC` of a record: the width
is 3 when the shift (`arg1 & 0xFFFF`) is 0x18 or 0x1C, else 1; it clears the bits, then ORs in `(arg2 & 0xFFFF) << arg1`.
The target stores the cleared word (`sw $v1, 0xC($a0)`), masks `arg2`, *reloads* the word (`lw $v1, 0xC($a0)`), ORs
and stores in the `jr` delay slot. Built with `sn-n64-281 -G0 -mips3 -O2` (the profile 8 of its 12 nearest matched
neighbours use); its per-function profile was KMC GCC 2.7.2 with scheduling off.

The source change, and the measured result before and after (scores, the judge used):

m2c's draft (`m = 3` / `m = 1` in the arms, one `p->f = p->f & ~(m << t);` after them) scored 260 under its own
KMC profile and 200 under SN 2.8.1 (fast_judge, the app's judge): the store and the reload were missing, since one
read-modify-write after the join lets CSE reuse the cleared value. Writing the clear in each arm,

    if (t == 0x18 || t == 0x1C) { p->unkC &= ~(3 << t); } else { p->unkC &= ~(1 << t); }
    p->unkC |= (arg2 & 0xFFFF) << arg1;

is exact under SN 2.8.1 (0; applied as a compiler_experiments trial with suggest). The two arms' stores are
cross-jumped into one store at the join, and the value reaching the second statement is no longer one pseudo, so it is
loaded again. No volatile, no scaffolding. From the saved best the library's `store_tail_into_arms` (and
`call_into_arms`, `tail_call_arm_repairs`) child is exact under SN 2.8.1 in one step: prove_chain --toolchain
sn-n64-281 --flags '-G0 -mips3 -O2' reached 0 at step 1.

Why the app did not find it: the profile probe judged the saved C under the neighbours' profile (200 < 260) and only
noted it four times over ten days. A closer neighbours' profile is adopted outright (adopt_neighbours), but this project
leaves compiler changes to review, and then nothing searched under it (climb_keys held only -O levels and the
project's most used profiles). The probe now searches under a closer neighbours' profile it could not adopt
(profile_probe.neighbour_lead_unadopted).

Failed experiments that would otherwise be repeated:

- A `volatile` field gives the store and reload but not the order (220): the volatile final store never fills the
  `jr` slot, and sched2's hazard tie-break puts `andi` before the store. A volatile cast on only one access: 60, the
  same `andi` row. `-fno-schedule-insns2`: 160. u16 parameters, a mask local, operand orders: no change.
- Under KMC GCC 2.7.2 the exact SN source scores 465.

What is controlled evidence and what is one function:

One function. The store-then-reload of a field after an if/else whose arms set the mask is the general tell: the
read-modify-write was in each arm.
