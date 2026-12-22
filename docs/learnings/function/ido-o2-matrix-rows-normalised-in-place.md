---
title: IDO -O2, floats stored to the frame and read straight back are spilled common subexpressions, not locals (11128 -> 0)
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An 87-instruction N64 leaf that scales the three rows of a 4x4 float matrix to unit length (inline `sqrt.s`, `div.d`,
`cvt.s.d`). It was listed under the project's `-O1 -mips1`. The target loads each element, stores it to the frame and
loads it back at once, and works on that copy:

```
lwc1 $ft0, 0x0($a0); swc1 $ft0, 0x20($sp); lwc1 $ft3, 0x20($sp); mul.s $ft0, $ft3, $ft3
```

Homes go down from `0x20($sp)` in the order the elements are read; the third row has two elements in `$ft4`, `$ft5` and one
at `0($sp)`, and is read from the matrix again at the end. `1.0` is built three times (`mtc1 $zero; mtc1 $at`).

The source change, and the measured result before and after (scores, the judge used):

Every hand draft and m2c took the frame words for locals (`x1 = a[0]; ...`). They are uopt's: seven of the nine element
expressions got no register. Isolated judge (`fast_judge.py`), then `suggest` in the app (`matched`, 0). The profile moved to
`-O2 -mips2` for this function only.

| source | score |
|---|---|
| saved best, elements in locals, `-O1 -mips1` | 11128 |
| the same source, `-O2 -mips2` | 7175 |
| m2c's draft, `-O2 -mips2` | 8393 |
| no element locals, `s1 = sum` for all rows, then `s1 = 1.0 / sqrtf(s1);`, `a[0] *= s1;` through an `f32 *` (or raw offsets) | 1290 |
| the same through a record pointer with a named member an element (`a->m00 *= s1;`) | 0 |

```c
s1 = a->m00 * a->m00 + a->m01 * a->m01 + a->m02 * a->m02;   /* s2, s3 */
s1 = 1.0 / sqrtf(s1);                                       /* s2, s3 */
a->m00 *= s1; a->m01 *= s1; a->m02 *= s1;                   /* the other rows */
```

decomp-repair rule `matrix_rows_normalised_in_place` (its PR #4459) writes the 1290 form from the saved best and from m2c's
draft; the existing `inferred_record_layout` then gives 0 from both.

Failed experiments that would otherwise be repeated:

- Six or all nine elements in locals under `-O2`, several hundred orders and spellings of sums, roots and reciprocals: 3301 at best. uopt gives
  the locals registers, and `1.0` too.
- Rows one and two in one array local: 1607. Their homes then match by hand-reversed subscripts only.
- `register` locals under `-O1 -mips2`: 800, every row right but the register numbers. A dead end: `-O1` never hands out `$f2`
  for a `register` float in a leaf (`$f12`, `$f14`, `$f16`, `$f18` only), so a target that keeps values in `$f2` is `-O2`.
- Dead address-of statements (`p = &x1;`) that keep the locals out of registers: 275, and unfaithful. That it came so close
  is the sign that the frame words are not variables.
- In the member form, each reciprocal right after its own row's sum instead of after all three sums: 3475.

What is controlled evidence and what is one function:

One function. The table's last two rows differ only in how an element is spelled. Hypothesis (IDO has no source): uopt treats
constant subscripts of one float pointer as the same object, and keeps the last row's elements across the stores;
members of a record it reads again.
