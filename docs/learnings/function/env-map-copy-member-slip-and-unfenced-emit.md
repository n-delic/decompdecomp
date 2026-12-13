---
title: env map copy member slip and unfenced emit
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A 4518-instruction textured-mesh emitter of an N64 game, SN GCC 2.7.2 with
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, a sibling of the lit quad renderer and the quad emitters already matched
(`lit-quad-renderer-uncopied-index-step.md`, `quad-emit-*`). Five mode loops (plain, scaled, lit, env-mapped,
env-mapped lit), each with a triangle and a quad copy of: light the vertices (`LIGHT` macro), read the UV bytes, pack
the texture page (`tpage = (v0 & 0xC0) / 16 + (u0 & 0xC0) / 64; ... tpage += D_801BE0F8[clut];`), a fog `if`, the
bucket code (`BUCKET`/`ENVBUCKET` macros) and the GPU words (`GW(g, a, b)`). The saved best (19346) had every
section's length right; the rest was register allocation and the order that follows from it.

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's judge (`fast_judge`, then `setup.py try`), each step from the previous:

- The env-map macro `ENV(I, k)` reads `vec[1] -= obj->py;` for each corner. Comparing the five mode loops' copies
  instruction by instruction (as the lit quad renderer's missing index step suggested) found the third triangle
  copy loading `0x50(obj)` (`pz`) where every other copy loads `0x4C` (`py`): an original-game slip. A third macro
  parameter, passed `pz` at that one expansion: 19346 -> 19201. Now the `macro_copy_member_drift` repair family.
- `GW` written as a plain `{ }` block (not `do { } while (0)`) at the function-body emit sites (the env emits and both
  bucket arms; the uses inside `BUCKET`/`ENVBUCKET` stay fenced): the target hoists the `D_8009B804`/`D_801C4A94`
  global loads above the GPU-word stores, which a loop note forbids: 19201 -> 17486. The `macro_call_unfence`
  every-call child found it once it was listed first and once a body declaring a typedef pointer (`Gfx *_g`) counted
  as one that needs braces.
- `LIGHT`'s body unfenced: 17486 -> 17305.
- In the env triangle copy, `u2 = D_801EA27C->uv[2].u * 16;` written `u2 = D_801EA27C->uv[2].u; u2 *= 16;`, and the
  same for `u1` and `v1`: each adds refs to the UV pseudo (34 instead of 30), raising its global-alloc priority
  (`floor_log2(refs) * refs / live * 10000`) above the colour pseudos, so `u2` gets `$s1` and the index giv is the one
  spilled (to `0xDC`), as in the target: 17305 -> 3915 -> 2885.
- Both bucket arms set `D_801E1EF4 = cursor;` before the second `GW(cursor--, ...)` rather than after it with a
  separate `cursor--;` (the sibling's order): 2885 -> 850.
- `ENVBUCKET` reads `D_800996C0[D_801C4A94].head` where it is tested instead of through a `head` local: 850 -> 650.
- The UV/texture-page fence closed after the fog `if` instead of before `tpage += D_801BE0F8[clut];`: the signed
  `/ 64` ends in a shift at the join after its rounding branch; with the loop note there the shift stays above the
  table load, and its input does not conflict with the load's `$a0`. Past the note, sched1 puts the table load first
  and the allocator keeps the shift's input out of `$a0`, as in the target: 650 -> 0 (each copy alone: 230 and 420).
  Now the `fence_end_through_branch` repair family.

Failed experiments that would otherwise be repeated:

- Plain braces only at the env emit lines (v2) made the native `cc1` spin past the judge's 20 s limit (the same
  happens with the table add moved inside the fence on the 650 source); the wibo `cc1n64.exe` compiles both in under
  a second. The judge reports "compiler timed out", not a score.
- Fencing the UV assignments of the env copies, or wrapping `u2`/`v2` in their own fences: 33257 / 40000+.
- The `tpage` packing as one statement with the table add, in any operand order (1765 .. 9705), the table add moved
  inside the fence alone (1915), re-reading the UV bytes from memory after the fence (7590+), and every position of
  the `clut` assignment (650, no change).
- `prove_chain --families all --max-judged 0` on the saved best reached 16507 in 8 steps, but its source stored the
  scale into the bucket counter and wrote through the global instead of the cursor: unfaithful, not submitted.

What is controlled evidence and what is one function:

One function. Each step was measured alone on the previous source, and the fence step on each copy alone; the
register explanations come from the `.lreg`/`.greg` dumps (`passes.py --save`) and `global.c`'s `allocno_compare`,
the barrier from `sched.c`. The `pz` read is a slip of the original game's source, not a compiler behaviour.
