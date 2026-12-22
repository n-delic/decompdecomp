---
title: KMC GCC 2.7.2: float temporaries the target keeps in one register per role are one variable each (205 -> 0)
kind: function
compiler: gcc-2.7.2-kmc
evidence: controlled
date: 2026-12-22
---

A 434-instruction N64 wheel-against-polygon contact test, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (the function's own
profile). It moves four wheel points into a track segment's frame, and for each edge of the wheel quad that crosses the
segment's plane tests the crossing point against a packed 2D polygon: cross products against each polygon edge,
`s = cross / denom` intersections clamped into a limit `lim`, and the deepest result kept.

The saved best (an m2c draft lightly retyped, 8899) had a 0xA0 frame and an `$fp` the target lacks. A rewrite from the
target, with the matched sibling probe function's `PackedVtx` record and `VTX_X`/`VTX_Z` macros, the frame arrays declared
in the order of their `$sp` offsets (`u16 runSegs[16]` at 0x10, `f32 origin[3]`, `delta[3]`, `local[4][3]`, `pts[16][2]`,
`mat[9]`; each array slot 8-aligned) and the two pool doubles as literals (`0.03125`, `0.0005`) was 2225 at the first
compile. Flipping the tail's two arms to the target's fall-through (`if (car->b840 == 2)`, `if (prev != NULL)`) gave 205;
decomp-repair's `branch_polarity` then `branch_orientation` reach the same state.

At 205 only 41 float-register rows were left. The target keeps one variable per role where the C had several
temporaries (judged with the app's judge through `fast_judge.py`, every subset measured):

| edit | alone |
| :-- | --: |
| A: `depth = lim * dy; if (depth < 0.0f) depth = -depth; if (maxDepth < depth) ..` as `lim *= dy; if (lim < 0.0f) lim = -lim; ..` | 175 |
| B: the first edge test `if (!(-prevX * pz > 0.0f))` as `cross = -prevX * pz; if (!(cross > 0.0f))` | 125 |
| C: `if (-y0 / y1 < 1.0f)` as `s = -y0 / y1; if (s < 1.0f)` | 140 |
| D: `denom = E; if (denom != 0.0f) { s = cross / denom;` (two sites) as `s = E; if (s != 0.0f) { s = cross / s;` | 205 |

A+B 95, B+C 60, A+B+C 30, all four 0. D is no better alone or with fewer than all three others.

What the allocator shows (`explain_regs.py`): `depth` was a global pseudo of its own (`$f4`) where the target multiplies into
`lim`'s `$f12`; the first test's product was block-local (`$f0`) where the target has the register every later `cross` gets
(`$f4`), and with those references `cross` outranks the polygon edge's `ex` for it; the quotients were block-local, their
`div.s` output tied to the dying operand (`$f0`), where in the target they are all `$f2`, one global pseudo `s`. So a float
register that holds several unrelated-looking values in the target is one variable in the source, and an expression tested
inline in ours that lands in that register was assigned to it first.

Failed or no-gain: `set_once_local_reuse` merges `ez` into `s` (205 -> 170), which is not the target's shape; D alone.
`disjoint_local_merge` and `block_temp_role_merge` offer nothing here, and no JSON rule produced any of A-D.
The library gap is on the repair list (request 1797983576-a9b0): multi-set locals merged into a dead float local, `y *= z` when
`y` dies in `x = y * z`, and inline float test operands staged into such a local. These are faithful only where the
local is dead, and the rule engine's `never_read_after` refuses sites in loops.

Controlled: every subset of A-D judged from the same 205 source. One function: the reading that a shared float register
means one source variable.
