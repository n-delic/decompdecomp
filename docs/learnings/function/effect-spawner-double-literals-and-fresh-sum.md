---
title: effect spawner double literals and fresh sum
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 387-instruction N64 effect spawner (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`; the same source without `-g`
scores 18485). It runs a loop over a u16 count, spawns an effect for a u16 kind through a `switch` (cases 3, 2, 4,
default, laid out in that order), and a second `switch` that fills scale, a direction `dir`, a `speed`, a vertical
velocity, gravity and spin from `randomRange`/`randomSymmetric` times two doubles (`ldc1` of 0x80063B70 =
0.017453291681077746 and 0x80063B78 = 256.0, both hoisted into `$fs3`/`$fs2`). A shared tail copies the position
and turns `dir` toward the caller's `angle` before `cosRad`/`sinRad`. The saved best (an m2c draft) was 14433.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` (the app's judge), confirmed by `compile_and_diff` at 0.
- Plain rewrite from the target (typed Effect record, two `switch`es, one `spawnEffectObject` call per arm, `if`/`else`
  for the colour word instead of a ternary, `fx->data = data = allocChunkData(0xC)`): 13470.
- `extern f64 D_80063B70` read inside the loop is reloaded after every call; `extern const f64` lets loop.c hoist
  it: 2825. As double literals (`* 0.017453291681077746`, `* 256.0`), the function's final form, exact once
  everything else was right. Literals and const externs are not the same: the literals are hoisted as move-insns
  (live the whole loop, like the `100.0f` holder), so their allocation priority drops below `speed`'s, and `speed`
  takes `$f22` as in the target. The const-extern form left `speed` in `$f26` (120), and no faithful source got
  past that: priority = floor_log2(refs) * refs / live * size, and a DFmode pseudo counts double. decomp-repair
  `double_literal_global` makes this step (120 -> 0 by itself, as the first step from 13470 -> 2705).
- Gravity stored after the velocity computation that ends in a call (`fx->velY = ...; fx->gravity = -25.6f;`): 585.
- `fx->data = allocChunkData(0xC); data = fx->data;` (read back) instead of the chained assignment: 385.
- `a = angle + dir; cosRad(a); sinRad(a);` instead of `dir = angle + dir;`: 0. The in-place sum swapped the add's
  operands and reordered the spilled `angle` reload against the home-position loads; all 630 faithful orders of the
  seven tail statements stayed at 45 or more with the in-place form. decomp-repair `float_sum_fresh_local` (new)
  proposes it in one step; the existing library needed four steps (normalised phase chains and statement swaps) from 385.

Failed experiments that would otherwise be repeated:

- `do { do { ... } while (0); } while (0);` around the velocity stores raises `speed`'s weighted refs past the
  doubles (fixes the float registers), but loop.c then hoists `&updateEffectObject` out of the wrapper (120-460).
- Copying the doubles into `f64` locals before the loop or the `if`: 630, 900.
- Wrapping the whole loop in one `do { } while (0)`: 3169.
- A tail copied into every arm: 16935.

What is controlled evidence and what is one function:

One function. The literal-versus-const-extern allocation difference is read from the `-dg` dump (passes.py) of
this function only.

A neighbour in the same project, func_80129B30 (a debris-like task), cannot reach 0 until func_80121DAC_raw_slot_06's
start is moved to 0x80121D9C: it calls that address, no symbol names it, and a C cast `(u8 *)func_80111FB0 + 0x1C`
makes cc1 emit `jal $31,sym+28`, which the assembler rejects. Its saved best is 2837.
