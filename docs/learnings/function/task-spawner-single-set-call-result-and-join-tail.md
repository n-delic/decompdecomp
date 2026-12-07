---
title: A task spawner: a call result's local set once, and a join tail in both arms (10195 -> 0)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

What the function looked like: a 349-instruction N64 task function (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`,
the project's usual profile; no profile change). It copies four `Vec3f` globals to the frame, allocates a collision
object (`obj = allocZeroedChunk(); obj->model = newModelInstance(NULL, 0, 0, 0);`), fills it, then loops up to three
frames testing the object against the other linked actor. On a hit it wraps an angle difference into (-pi, pi], picks
an animation record from a pointer table, sets the other actor's animation in an `if`/`else`, runs a 4-case joint
switch and plays an effect, then `break`s out of the loop.

The source change and the measured result (app judge, `fast_judge.py`, confirmed by `compile_and_diff`):

| step | edit | score |
|---|---|---|
| 0 | saved best (m2c draft with a stale `gLinkedPair` symbol that no longer links) | 10195 |
| 1 | hand rewrite from the target: `Vec3f` struct copies for the four offsets, frame locals in target order (`f32 hit[3]; f32 corners[8][3]; u8 box[0x30]; f32 pos[3]; f32 mtx[4][4]`, then the four offsets), `u16` loop counter, `u32` switch value, one call per arm, `gLinkedActors[0/1]` | 2095 |
| 2 | the "ok" flag as `ok = 1; if (A == 0 && other == act[0]) ok = 0; else if (B == 0 && other != act[0]) ok = 0;` (jump.c turns the second arm into `ok &= -(other == act[0])`, the target's `xor; sltiu; negu; and`), `u16` animation ids (`lhu`, not `lh`) | 460 |
| 3 | the table read stored into `obj` (m2c's reuse) instead of its own local: obj and the record now share `$s1` | 100 |
| 4 | `((ObjHead *)obj)->model = ...`: a struct-member store (MEM_IN_STRUCT) lets sched move the scalar `gCurrentTask` load above it | 25 |
| 5 | the reuse undone again (`anims` its own local) | 250 |
| 6 | plus `other->flags |= 1` copied from after the `if`/`else` into both arms | **0** |

Why 4 -> 6: sched.c `adjust_priority` raises an insn that births a pseudo to the block's top priority only when
`birthing_insn_p` holds, which needs `reg_n_sets == 1`. With `obj` set twice (step 3) the copy `move $s1, $v0` after
`allocZeroedChunk` stayed before `newModelInstance`'s argument moves; with `obj` set once it moved down and reorg put it
in that call's delay slot, as the target has. But splitting changed global alloc's priorities
(`floor_log2(refs) * refs / live`): `obj` 28 refs / 66 live = 1.697 now beat `other` 39 / 117 = 1.667, so they swapped
`$s0`/`$s1`. Copying the join tail into both arms adds two (loop-weighted) references to `other`; cross-jumping merges
the arms' tails again, so the code is unchanged, and `other` outranks `obj`. The record local then reuses `obj`'s `$s1`.

The permuter side: from the step-5 source the library already reached 0 (`cross_jump_join_tail`,
`table_slot_self_stage`); from the step-4 source nothing improved 25 in 400 children, because the split alone scores
worse. decomp-repair's `call_result_local_split` family now splits such a reused call-result local (only when the
reuse is in a block that ends in `break;`/`return` and the local is not named after it) and offers the split combined
with every `cross_jump_tail_copy` child (`call_result_local_split_tail`).

Failed experiments that would otherwise be repeated:
- `(obj = allocZeroedChunk())->model = ...` (any cast spelling): moves the copy late but adds a second pseudo and a
  `move` (105); `tmp = alloc(); obj = tmp;` (25, unchanged); a `void *`/`u8 *` return type (25).
- Lowering `obj`'s priority by moving `angle = 0.0f` / `i = 0` before `other`'s assignment, `do`/`while` or `while`
  loop forms, an `if`/`else` or `?:` for `other`, the anim call as one call with `?:`, `u8` return for the hit test:
  all 250 or worse. A `goto` loop drops the loop notes and the hoisted `2*pi` register (1287).

What is controlled evidence and what is one function: the sched.c and global.c mechanisms are read from the KMC GCC
2.7.2 source and the `passes.py` allocation table; the scores are this one function.
