---
title: A bounding-zone merge's per-axis min and max as stored conditional expressions (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

A 321-instruction N64 routine, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, that adds an object record (a 3x3
matrix copied from a table, a position, a radius) and then merges it into the first bounding zone that stays under a
count and size limit: per axis, the zone's min against `pos - r` and its max against `pos + r` into two `f32[3]` stack
arrays, the half-extent kept as the zone's radius, the centre the midpoint, and the radius grown to the corner
distance with the inline `sqrtf` (`sqrt.s; c.eq.s; bc1tl; jal sqrtf`). Otherwise it opens a new zone. Its m2c draft
had sat at 8315 for 42 autopilot attempts (wrong record types, the table entry's matrix pointer read as a `u16`, one `sp10` word
for the two arrays).

Judged with the app's judge-worker (`fast_judge.py`), then `compile_and_diff`:

- A typed rewrite from the target (records for the object, the zone and the table entry, `s16` counters, two
  `f32[3]` locals, `for` loops): 2003 at the first compile, with the frame 8 bytes short.
- `z = &zones[count++];` written as `z = &zones[count];` then `count++;`: 1140. With the step in the subscript the
  short count is read `lhu` and extended; apart it is one `lh`, and the `addiu 1; sh` reuses its register.
- The two clamps, m2c's way, `lo = pos - r; if (min < lo) { lo = min; } mn[j] = lo;` and
  `hi = pos + r; if (hi < max) { hi = max; } mx[j] = hi;`, as conditional expressions over the operand:
  - the min alone as `mn[j] = (min < pos - r) ? min : pos - r;` (straight into the store): 320;
  - the max alone as `hi = (pos + r < max) ? max : pos + r;`: 820;
  - both: **0** (the frame difference went with them).
  - `D = v = (B < E) ? B : E;` on both sites is also 0, and keeps `v` assigned (the library's form).

Failed or worse spellings, so nobody repeats them:

- The min as a self-select into its local, `lo = (min < lo) ? min : lo; mn[j] = lo;`: 1165 (worse than the `if`).
- The min selected into the local and then stored, `lo = (min < E) ? min : E; mn[j] = lo;`: 1140 (no change);
  only the select written into the store moves it.
- The max as a self-select `hi = (hi < max) ? max : hi;`: 1140 with the min still an `if`, 345 with the min stored.
- Copying `pos + r` into a third local and selecting from it (`sum = pos + r; hi = (sum < max) ? max : sum;`): 380.

The target fills the max test's delay slot with the copy into the selected value's register
(`bc1f; mov.s $ft0, $fv0`, then `mov.s $ft0, $fv1`), which the `if` form never gives: there `hi` itself is live across
the test.

decomp-repair rules: `copy_guarded_bound_select_store` (the two clamps, #4698) and
`address_of_postinc_subscript_split` (the count's step, #4700); from the typed rewrite `prove_chain` goes
2003 -> 863 -> 0 with them.

This is one function; the per-site scores are controlled (one edit at a time on the same source).
