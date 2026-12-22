---
title: IDO -O2 determinant: a zero-started accumulator gives the float registers and spill slots
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 42-instruction leaf in an N64 puzzle game returns the determinant of a 3x3 float matrix: nine loads, twelve `mul.s`,
three fields spilled in a 0x20 frame (`swc1 $f10, 0x18($sp)`), no call. The project's own profile is `-O1`, where the
saved best was 2812; no spelling of it could match there. Read the profile first: `-O1` ugen never keeps nine loads
live and spills the excess to unnamed slots, that is uopt's work, and a `mul.s` straight after the `lwc1` it reads
(no `nop`) is `-mips2`.

The source is the accumulated form, started from zero:

```c
det = 0.0f;
det += m[0] * m[4] * m[8];
det -= m[0] * m[5] * m[7];
det += m[1] * m[5] * m[6];
/* ... six terms */
return det;
```

Measured with the exact judge, all under the profile above:

| source | score |
|---|---|
| `return a*e*i - a*f*h + ...;` in one expression | 1997 |
| `det = ` the same one expression `; return det;` | 2906 |
| `det = 0.0f; det += ` the one expression | 2906 |
| one statement per term, first one `det = a*e*i;` | 42 |
| one statement per term after `det = 0.0f;` | 0 |
| `det = a*e*i;` first, `-g3` added | 222 |

The zero and its add emit nothing, but they still decide which loaded value takes `$f0` and which slot a spilled one
gets: at 42 the only rows left were the first three loads' registers and the slot of `m[1]` (0x14 for 0x18). So a
rotation of the first float registers in an `-O2` sum is a hint for a missing `= 0.0f`, not for another operand order:
every order of the factors in one term at a time gave 40 or worse.
`m[3][3]`, `f32 *` and a cast from `void *` compile the same.

Repairs: decomp-repair rules `float_sum_return_accumulated` (a returned sum of three to six terms) and
`pointer_copy_initializer_inline` (a `void *q = p;` copy read once), #4181. From the closest C the app kept: 1992 -> 36 ->
10 -> 5 -> 0, the last two by `allocation_lever`.

Failed experiments: a local for each field or product under `-O2` (2877 to 3892, extra spills), the cofactor form
(2877), pads and `volatile` locals under `-O1` (2812).

One function's evidence for the rewrite. Why the folded zero changes the colouring is a hypothesis (uopt meets the
accumulator before the loads); IDO's source is not available to confirm it.
