---
title: An uninitialised frame scalar is the out array's element; loop pointers at the body head order the hoists (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

## Symptom

A 214-instruction N64 collision push-out (a racing game): a one-pass `do { } while (i < limit)` loop that takes the
vector from a box to the object, rotates it into the box's frame with `mulMat3Vec3(v, out, (char *) obj + 0x814)`,
tests the result against the box's extents, builds a 3x3 frame matrix from the normalised vector and pushes the object
back. The saved best stood at 422: an extra `sdc1/ldc1 $f24`, a frame of 0xB8 where the target's is 0xB0, and the
0.6f constant in `$f24` instead of being reloaded.

## Source change and measured result

Each step judged with the app's judge (`fast_judge.py`, then `compile_and_diff`), under the function's own profile.

1. **422 -> 75.** m2c's `f32 sp50;`, never assigned and read in the extent tests just after
   `mulMat3Vec3(sp38, sp48, mat)`, is the call's out vector's z: `sp48[2]` (0x48 + 2 * 4). The target loads it with
   `lwc1 $f2, 0x50($sp)`; as a scalar it took a callee-saved float register, which pushed a constant to `$f24` and
   grew the frame. Keep `f32 sp48[4]` in its block: the same fold with the array moved to the function's top level
   scores 237.
2. **75 -> 40.** `obj->f0 + ref[3]`, not `ref[3] + obj->f0` (the target loads the field first). `commute_factor`
   finds it.
3. **40 -> 20.** The frame matrix's stores, m2c's scheduled order wrapped in a search's `__typeof__` block, written
   as rows 1 and 2 (`m[3..5] = v`, `m[6..8] = up`) and then row 0 (`m[0] = -v[2]; m[1] = 0; m[2] = v[0];`, their
   cross product). Index order 0..8 scores 71, the unwrapped scheduled order 50.
4. **20 -> 0.** Preheader order: the target sets `$s1 = $sp + 0x38` (the vector's frame array) before
   `$s5 = obj + 0x814` (the matrix pointer). Write both as pointer locals set at the top of the loop body,
   `d = sp38; mat = (char *) obj + 0x814;`, with every later use of `sp38` in the loop written through `d`.

## Why step 4 (loop dump, `passes.py`)

A pointer assigned before the loop is emitted in the preheader ahead of every hoisted invariant. `&sp38` is a movable
only from its first use as a call argument (insn 84, "savings 2 moved to"), so it came after. Set at the body's head,
`d = sp38` (insn 31) and `mat = ...` (insn 34) are both user-variable movables, and move_movables hoists them in insn
order, giving the target's order. The same mechanism as the element pointer locals of an SN 2.7.2 pad loop (repair
request 1797892150-390a).

## Failed experiments that would otherwise be repeated

- `mat` moved into the body alone: 20. `d` alone, `mat` in the preheader: 20. Only the two together give 0.
- `mat` written inline in both calls (no variable): 827. loop.c doesn't hoist the `addiu` into `$a2`, so a saved
  register goes unused and the frame shrinks.
- `d = sp38` in the preheader: 2992 (the stores go through `$s1` instead of straight off `$sp`).
- The double `do { } while (0)` fence around the first `+=` in the saved best isn't load-bearing: exact with or
  without it.

## Controlled evidence and what is one function

One function. Every score above is the app's judge on this function. The matched source keeps m2c's casts and
names. Repair requests: 1797911992-7831 (`frame_scalar_aggregate_member` for a block-local array), 1797911992-ff96
(store-run row rotation), 1797911992-b788 (pointer locals at the loop body's head).
