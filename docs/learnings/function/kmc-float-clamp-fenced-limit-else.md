---
title: A float clamp whose bound a search fenced into a local and whose value it pinned in the frame is an if/else
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's per-racer part updater, 146 instructions, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (the
function's own profile, unchanged). The saved best (187, the autopilot's searched m2c draft) had 12 stack rows (a frame
of 0x30 where the target has 0x28, from `swc1 $f4, 0x10($sp)`) and a clamp whose compare ran the other way: target
`add.s $f0; li 2.5 -> $f2; c.lt.s $f0, $f2; bc1t; mov.s $f4, $f0` (slot) `; mov.s $f4, $f2`, ours `mov.s $f4, $f0`
before the compare and `bc1f`. The clamp in the saved best:

```c
(void)&temp_fv0;
temp_fv0 = (M2C_FIELD(temp_s0, f32 *, 0x438) / 40.0f) + 0.5f;
var_ft0 = temp_fv0;
do { do { limit = 2.5f; } while (0); } while (0);
if (!(temp_fv0 < limit)) {
    var_ft0 = 2.5f;
}
```

The source change, and the measured result before and after (scores, the judge used):

| edit | score (fast_judge, the app's judge) |
| --- | --- |
| saved best | 187 |
| `(void)&temp_fv0;` dropped only | 320 |
| `limit` inlined only (`frame_copy_local_fold`) | 187 |
| if/else written, `(void)&` kept | 272 |
| `(void)&` dropped, `limit` inlined, m2c's default copy kept | 320 |
| same, `v = x < 2.5f ? x : 2.5f;` or `if (x < 2.5f) v = x; else v = 2.5f;` | 215 (only `bc1f` for `bc1t` and three register rows) |
| same, `v = x > 2.5f ? 2.5f : x;` | 205 |
| same, `if (!(x < 2.5f)) { v = 2.5f; } else { v = x; }` | 0 (the app recorded the match) |

The `!(x < K)` test with the constant arm first is the one that gives `bc1t` with the copy of `x` in its delay slot;
the `<` test with `x` first, the ternaries and m2c's default copy before the `if` all invert the branch or put the copy
ahead of the compare.

decomp-repair `fenced_limit_clamp_else` (rules/, #4110) writes all three edits as one child from the saved best (187 ->
0). The library had each piece: `frame_copy_local_fold` (tie), `frame_fence_strip_address` (worse) and
`default_into_else` (0, but it fires on the clamp only once the fenced local is gone), so `prove_chain --families all`
stopped at step 1 and `--combine 10` found no pair.

Failed experiments that would otherwise be repeated:

- `v = x; if (!(x < 2.5f)) v = 2.5f;` with or without a `limit` local: 320.
- `v = 2.5f; if (x < 2.5f) v = x;`: 315. `v = x >= 2.5f ? 2.5f : x;` and `2.5f <= x ? ...`: 400.

What is controlled evidence and what is one function:

One function; the scores are the app's judge. Which spelling gives the `bc1t` polarity was not traced in the compiler's
passes.
