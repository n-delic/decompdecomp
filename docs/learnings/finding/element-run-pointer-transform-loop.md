---
title: A point transformed in a loop is read and written through one element pointer
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 -mno-check-zero-division
evidence: observation
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:
A 1003-instruction N64 ring effect in an overlay with a raw (unrelocated) literal pool. It builds five points in a
stack array `Vec3f spA0[5]`, transforms each by a 3x3 matrix into `Vec3f spE0[5]` in a loop, and hands each result to
a vertex helper. The target forms each element address once: it hoists `addiu $t2, $sp, 0x30` (the frame's
virtual-stack-vars base) out of the loop into a spill slot, then `addu $v0, $s1, $t2; addiu $v0, $v0, 0x70` and three
`lwc1 0/4/8($v0)` for the source point, and `addiu $v0, $v0, 0xb0` with three `swc1 0/4/8($v0)` for the result.
Flags: the function's own, plus `-mno-check-zero-division` (the target's `divu` has no `break 7` trap).

The source change, and the measured result before and after (scores, the judge used):
Local fast judge with the divide flag, the literal-source score corrected for the raw pool rows (about 150 a row,
see raw-pool-literals-unrelocated-overlay), with the count of real differing rows:
- stores `spE0[j].x = ...` written `(&spE0[j])->x = ...` (an INDIRECT_REF of a PLUS, not an ARRAY_REF): 103 -> 100 rows;
- reads `x = spA0[j].x; y = ...; z = ...;` written `p = &spA0[j]; x = p->x; ...`, reusing the function's existing
  `Vec3f *p` (it is set to `&spE0[j]` two lines later): 87 -> 62 rows, the biggest single step of the session;
- the stores through a second pointer `q = &spE0[j]; q->x = ...`: 62 -> 55 rows.
A new pointer local for the reads instead of the existing `p` was much worse (141 rows): the extra pseudo moved the
loop's allocation. decomp-repair's `element_run_pointer` / `element_store_arrow` propose each step (reuse children
first). The target's hoisted base is still `$sp+0x30` with `+0x70` added per iteration where the candidate hoists
`$sp+0xa0`; no spelling tried (`spA0 + j`, `&*(spA0 + j)`, byte-cast sums, `&j[spA0]`) changes that.

Failed experiments that would otherwise be repeated:
- Every load spelled `(&spA0[j])->x`, or `(spA0 + j)->x`: worse (104-144 rows).
- Renaming the loop counters among `i/j/k/m` (declaration order) to swap a model loop's outer and inner counters
  between `$s1` and `$s2`: no change; the inner counter outranks the outer one (13 refs/116 live vs 10/149).
- `obj = func() % 3;` instead of `obj = func(); obj %= 3;`: worse.

What is controlled evidence and what is one function:
One function, not matched yet (55 real rows left: the hoisted frame base, the model loop's counter registers, a
modulo constant's register and the timer block's increment register). The steps were measured one at a time on the
same base.
