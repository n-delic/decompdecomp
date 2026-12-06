---
title: an actor spawner's stores through a struct let the scheduler hoist a global's load above them
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-06
---

What the function looked like: a 231-instruction N64 actor spawner (KMC GCC 2.7.2, flags above). It allocates a
0x22C-byte actor, fills about twenty fields, stores the actor through `gCurrentTask->0x24`, calls an initialiser and
then loops forever on per-frame calls. The saved best (1290) spelled every field as `F(actor, T *, off)` with a local
copy of m2c's field macro, `#define F(e, t, o) (*(t)((s8 *)(e) + (o)))`.

The source changes and measurements (the app's judge; each row on top of the previous one):
- `initTrackTiming(actor, 2304.0f, 1.919862f, 5, 5, 5)` with an `f32, f32` prototype instead of the words
  `0x45100000, 0x3FF5BE0A` as `s32`: the first argument is a pointer, so the floats travel in `$a1`/`$a2` and the
  constants' `lui` move to the top of the block. `1.9198622f` gives `...be0b`; `1.919862f` gives the target's
  `...be0a`. 1290 -> 700 together with the next row.
- m2c's `var_a2 = 0xB; var_a3 = &a; goto block_17; ... block_17: getJointMatrix(...); updateTrailSegment(...);`
  written as the two calls in each arm (`if (x == p->20) { calls } else if (x == p->24) { calls }`): the target sets
  `$a0`/`$a1` per arm and cross-jumping merges the tail.
- `(s8 *)&func_80125678 + 0x8C` and `+ 0x28` written as the symbols at those addresses (`D_80125704`,
  `D_801256A0`): with one base symbol cse derives the second address from the first (`addiu $v0,$v0,-0x64`); the
  target builds each with its own `lui/addiu`. 450 -> 120 (on the struct-less source; the rows below were left).
- The actor pointer typed as a struct whose members sit at the offsets used (`temp_v0->m194 = 4;`): 450 -> 0 with
  the other rows in place (120 -> 0 with the task-local variant). The only difference left before it was the load of
  `gCurrentTask` sitting below every store through the actor; the target has it after the `0x198` store. Our greg dump
  showed the load depending on all fourteen stores before it. GCC 2.7.2's `true_dependence` treats a
  `MEM_IN_STRUCT_P` reference and a scalar at a fixed address as independent, so with member stores the first
  scheduler is free to lift the load (hypothesis from the dumps and the pass's source, not traced further).

decomp-repair `struct_retype_raw_offsets` already writes this struct view, but only for `M2C_FIELD(...)` spellings;
`field_macro_struct_retype` reads a source-local macro of the same shape and offers the same child (450 -> 0 here).

Failed experiments: moving the `*F(gCurrentTask, ...) = actor` statement anywhere in the block (best 700, its own
place); reading `gCurrentTask` into a local at each position in the block (best 120 before the struct view, 360 at the
target's position, then a move-one-line hill climb over the stores stayed at 120); `prove_chain --families all` from
the 450 source stopped at 305 (`loop_invariant_key_copy`, `statement_scope_weight`).

Controlled evidence: one function. The macro rename is mechanical; the struct effect on the scheduler is the known
`MEM_IN_STRUCT_P` rule and should repeat wherever a global is loaded after stores through a raw-offset pointer.
The cse row (two symbols for one base) and the float-argument row have no library family yet.
