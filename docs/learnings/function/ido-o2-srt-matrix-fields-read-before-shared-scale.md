---
title: IDO -O2, a loaded field's register is the one its scaled value comes back to: read all the fields first, then scale each local in place (4571 -> 0)
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
families: float_fields_read_before_shared_scale, float_web_rehome, reload_temp_inline, statement_slide_far
---

What the function (or case) looked like and the exact compiler and flags:
A 116-instruction N64 builder of a scale, rotate and translate matrix: three angles times one f64 constant, the sine and cosine of
each, nine sums of products, the position copied, four words set to 1.0f. It was listed under `-O1 -mips2` (saved best 12171), but
the target has `sdc1`, `ldc1` and filled delay slots: `-O2 -mips2`, where the closest saved C scored 4571.

The tell in the target: `lwc1 $fs0, 0x10($a0); cvt.d.s $ft0, $fs0; mul.d; cvt.s.d $fs0, $ft1`, and the same for the third angle in
`$fs1`. The raw field sits in the register of the scaled value, so both are one variable. `a = p->x * K;` reads into a temporary.

The source change, and the measured result before and after (scores, `fast_judge.py`, then the app at 0):

| Edit, from the closest saved C | Alone | All the others without it |
| --- | --- | --- |
| `a = p->x; b = p->y; c = p->z; a *= K; b *= K; c *= K;` | 4038 | 4919 |
| the second value of a reused local in a local of its own | 5085 | 3324 |
| the m2c product temporaries written where they are used | 4145 | 305 |
| the position's third word stored before the run of 1.0f | 4181 | 110 |
| the locals declared in the order of the target's homes | 4571 | 14 |
| the three scale fields read before the products | 4571 | 0 (not needed) |

All together 0. A short rewrite with a record parameter and an `f32 (*)[4]` was 4956 with each read and its scale in one statement, then 0
at the next compile, with the reads first and the scale fields in locals.

The library's chain from the saved C: 4038 (`float_fields_read_before_shared_scale`, new), 427 (`float_web_rehome`), 122
(`reload_temp_inline`), 12 (`statement_slide_far`). Before the rule its greedy chain stopped at 2410 on its cap of 400 variants. The
last 12 are stack rows only.

The last step: every declared f32 has a 4-byte home from the frame's top down, in declaration order, also one that stays in a
register. So the target's spill homes (0x60, 0x4C, 0x48, 0x44, 0x38 in a 0x68 frame) give five places in the declaration list, and the
holes between them are the register locals. Which register local fills which hole changes nothing: two different fillings were both 0.
No family does this yet; it is on the repair list.

Failed experiments that would otherwise be repeated:
No edit gains more than 540 of the 4571 on its own, two gain nothing and one is worse. Earlier agents looked for the 0x68 frame by adding `register`.
Do not trust the `spXX` names for the declaration order once a repair has moved values between locals: read the diff's stack rows.

What is controlled evidence and what is one function:
One function, each edit judged alone and left out of the full set. The two fillings of the holes are the only control of the home rule here.
