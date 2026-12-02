---
title: A copy taken from the value about to be overwritten keeps the first scheduler's order
kind: finding
compiler: SN64 GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: verified
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 516-instruction N64 particle-emitter draw function (a texture-load display list, then four vertices per particle),
SN64 GCC 2.8.1 with the flags above. It rotates two corners by the camera's yaw. The corner extent `x2 = size` is
copied into `y2` and `z2`, and then `z2` and `x2` are overwritten with the rotated values. The target's tail reads
`sw y2 (0xA4); sw x2 (0xA0); lw p, 0xC4(obj)`. Candidates that compiled the same instructions put the `parts` load
above the `y2` store.

The rule (read in the `-dS` dumps, cse/flow/sched): cse rewrites `z2 = y2` into `z2 = x2`, so both copies read `x2`.
A copy that reads `x2` has a REG_DEP_ANTI edge to the later `x2 = t`, and sched1 must keep it ahead of that store.
Written `z2 = x2; ...; y2 = z2;`, the copy depends only on `z2`'s overwrite. It is also a single-set pseudo, which
gets sched1's `7f000001` boost. So it is launched as soon as it is ready and lands after the unrelated load.

The source change, and the measured result before and after (scores, the judge used):

- The saved best (a union scratch, `volatile` reads and loop scaffolding, 362 under the old `-mfp64` profile, 62 in
  an `-mfp32` trial) was rewritten as plain C from the target's stack homes. Spills at 0x90..0xA4 are `h`, `alpha`,
  `x1`, `y1`, `x2`, `y2` in declaration order, and the early 0xA0 store/reload and the late 0xA0 store are one
  variable, `x2 = size; ... x2 = t;`. One rotation temporary `t` serves both corners, `fade` holds the alpha product
  (`fade = (alpha * fade) >> 8`; an `s16` result gives `srl`), and three colour locals are set to 0xFF at the entry.
  With `if (obj->parts == NULL) return; p = obj->parts;` this scored 130 (fast_judge, -mfp32).
- `z2 = x2; ... y2 = z2;` -> `y2 = x2; z2 = y2;`: 330 -> 0 from the plain state with `p = obj->parts` before the
  test, and 130 -> 0 from the state above. The app recorded the function as matched with a per-function -mfp32
  profile. decomp-repair `snapshot_copy_chain` (#2450) makes that edit. Before it, the full library (0.6.624, all
  1298 children) had no child below 330.

Failed experiments that would otherwise be repeated:

- `p[r]` instead of `p++` (so that `p` is set once): 1700. The loop then loses the target's `p` / `p + 8` givs.
- Every order of `y2 = z2`, `x2 = t`, the `z2` rotation and the `parts` load, with five spellings of the null test
  and four of the `z2` rotation (262 candidates): best 130. No order puts the `y2` copy ahead while it reads `z2`.

What is controlled evidence and what is one function:

The match and the family's 330 -> 0 step are one function, judged by the app. The anti-dependence mechanism is read
from this function's cse and sched dumps, comparing the two spellings. It has not been checked on a second function.
