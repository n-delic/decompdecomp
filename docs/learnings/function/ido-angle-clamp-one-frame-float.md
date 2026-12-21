---
title: IDO -O1, m2c's temp, spXX and converted temporary are one float frame local, and its result local is the parameter
kind: function
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 119-instruction N64 angle clamp, `f32 f(f32 from, f32 to)`: difference, wrap both ways, a small window returns `from`,
else a quarter of the difference is clamped (`c.lt.s`, `cvt.s.d`) and added to `to`. IDO 7.1 `-g3 -O1 -mips1` (a `nop` after loads);
the function was on a profile without `-g3`. The target has one float in the frame, at `4($sp)`, and a frame of 8 bytes.

The source change, and the measured result before and after (scores, the judge used):

The app's record was 344. The saved C is 224 in the standalone judge under the right profile, and it had lost a value: the small window's arm no longer
set the result (the target's `mov.s $f14, $f12`). An earlier saved source still had it. From that one, standalone judge, each
edit alone and then together (exact in the app):

| edit | alone |
|---|---|
| start | 1303 |
| result local of both arms -> the parameter: `arg1 = arg0;` / `arg1 = arg1 + sp4;` / `return arg1;` | 555 |
| `f32 t = E; sp4 = t; if (t > 10.0f)` -> `sp4 = E; if (sp4 > 10.0f)` | 632 |
| `temp = E; if (temp > K) { sp4 = temp - C; }` -> all `sp4` | 1165 |
| first two | 20 |
| all three | 0 |

decomp-repair rules `return_local_into_dying_parameter`, `converted_store_temp_fold` and `conditional_step_source_merge`: 1303 -> 555 -> 20 -> 0,
the best child first.

Failed experiments that would otherwise be repeated:

- `prove_chain.py --families all` stopped at 214 from the same start and at 216 from the saved best.
- Two families made the loss, each with a lower score: `sum_into_dying_operand` renamed the result only in the arm with the sum,
  `split_scalar_lifetime` renamed a set in one arm with a read in the other. When a target's register `move` has no counterpart
  in the saved C, read the older saved sources before repairing the best.
- The order of `sp4 = 0.0f;` and `arg1 = arg0;` does not matter: both are exact.

What is controlled evidence and what is one function:

One function. Reasons read from the rows: at `-O1` each name has a frame home, so a second name shows as a second `swc1` and 8 more bytes of frame.
