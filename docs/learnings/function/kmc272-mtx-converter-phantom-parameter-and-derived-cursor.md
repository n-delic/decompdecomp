---
title: A float-matrix-to-Mtx converter held at 585 by a phantom parameter and m2c's derived cursor (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 43-instruction N64 leaf, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`: libultra's guMtxF2L cut to three rows. It reads
`mf[i][0..2] * 65536.0f` for three rows, writes the integer halves at `m[0], m[1]` and the fractions at `m[8], m[9]`, steps
`m += 2`, and ends with the last row as `0, 1` / `0, 0`. The target keeps the Mtx in `$a1`, the float matrix in a copy
(`move $t0, $a0`), `0xFFFF0000` hoisted into `$t2`, and one combined giv `$a3 = $a1 + 0x24` for the fraction stores
(`sw -4($a3)`, `sw -0x20($a3)`, `sw 0($a3)`).

The saved best (585, eight agents) had `(void *arg0, f32 unused_parameter, s32 *arg1)`, an `unused_parameter_insert` child that
moved the Mtx to `$a2`, and m2c's `var_a3 = var_a1 + 0x24;` cursor stepped beside `var_a1`, inside fences.

The source change, and the measured result before and after (scores, the judge used):

Exact (app judge, byte-identical):

```c
void func_800CA860(f32 mf[][4], s32 *m) {
    s32 i;
    s32 e1, e2;

    for (i = 0; i < 3; i++) {
        e1 = (s32) (mf[i][0] * 65536.0f);
        e2 = (s32) (mf[i][1] * 65536.0f);
        m[0] = (e1 & 0xFFFF0000) | ((e2 >> 16) & 0xFFFF);
        m[8] = (e1 << 16) | (e2 & 0xFFFF);
        e1 = (s32) (mf[i][2] * 65536.0f);
        m[1] = e1 & 0xFFFF0000;
        m[9] = e1 << 16;
        m += 2;
    }
    m[0] = 0;
    m[8] = 0;
    m[1] = 1;
    m[9] = 0;
}
```

Measured with `fast_judge.py` (the app's judge-worker):
- the phantom parameter dropped from the saved best alone: 585 -> 675 (worse alone: a local optimum);
- from the m2c shape with the right signature (1695), `prove_chain --families all` gives pointer_walk_to_index 540,
  unguarded_do_for 245, then nothing in 960 children;
- at 245, folding `M2C_FIELD(var_a3, s32 *, var_t1 * 8 + K)` into `M2C_FIELD(var_a1, s32 *, K + 0x24)` alone: 325; with
  `var_a1 += 8;` also sunk below the folded stores: 0;
- the same fold done first on the do/while form (1695 -> 1035), then field_cursor_index: 0; or with the float walk indexed
  (260), early_step_do_while_for (cursor step before the counter's): 0.

The third value in its own variable instead of reusing `e1`: 620 (one multi-set pseudo gives the target's shared `$a2`).
`(u32) e2 >> 16` versus `(e2 >> 16) & 0xFFFF` makes no difference. A `<< 16` masked with `& 0xFFFF0000` (guMtxF2L's own
spelling) emits an extra `and`: the target has none. Two cursors `ai`/`af` (guMtxF2L's `*(ai++)`) give two bivs: 1185-1830.

Failed experiments that would otherwise be repeated:

- Keeping the saved best's `f32 unused_parameter`: every search returns to it (prove_chain re-inserts it at step 1).
- `cursor_lockstep_fold` proposes nothing on any of these states: it folds subscript uses (`q[k]`) only, not m2c's
  `M2C_FIELD(q, T *, off)` byte offsets (repair list 1797916313-1b56). `unused_parameter_insert` has no check against the
  argument registers the target reads (repair list 1797916313-b3d3).

What is controlled evidence and what is one function:

One function. The step results are each a single judged source; the bisection (620 with a separate third variable, 0 with
the reuse) is a controlled one-edit pair.
