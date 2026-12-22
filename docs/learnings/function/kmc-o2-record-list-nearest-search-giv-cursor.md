---
title: A record-list nearest search: m2c's member cursor folded into the record pointer, the && as nested ifs (KMC GCC 2.7.2 -O2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 213-instruction record setter, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the function's own profile). It fills
one 0x54-byte record from three tables indexed by a player count (`lh` once, `sll 2; addu` for `*5`, then `sll 1` for the
two halfword tables and `sll 2` for the float table), then walks a NULL-terminated list of 12-byte records
(`{ s16 x, z, range, a, b, c; }`, `range == 0` ends it) for the nearest entry within range, calling a 2-D length on
`x - pos[0]`, `z - pos[2]` (`cvt.s.w`, `sub.s`, `jal`, `trunc.w.s`). The loop keeps two pointers, `$s1` (the record) and
`$s0 = $s1 + 4` (GCC loop.c's giv for `&p->range`, read `-2($s0)` and `0($s0)` and stepped `addiu 0xC` in a branch slot).
The tail interpolates three fields by `t` with float-to-`u16` conversions (`c.le.s` against `0x4F000000`, `bc1tl`, `or`
with `0x80000000`).

The source change, and the measured result before and after (scores, the judge used):

The saved best was m2c's draft (4125). Written from the target, in order (fast_judge, the app's judge):
- typed externs (`u16 T[]`, `s16 T[]`, `f32 T[]` indexed `playerCount * 5`, a `Cone *L[]` indexed by an `s8`), the loop as
  `for (; c->range != 0; c++)` with `s16 d = vec2Length(c->x - pos[0], c->z - pos[2]);`, the tail as
  `if (found->range <= rec->m38) t = ..; else { lim = ..; if (!(best < lim)) return; t = best / lim; }` and plain
  `rec->m4C = found->m6 + t * (rec->m4C - found->m6);` (the `u16` member gives the unsigned conversion): 2080.
- `if (d < c->range && d < best)` as two nested `if`s: 1185. With `&&` GCC 2.7.2 emits `slt; slt; and; beqz` (one branch);
  the target has two `beqz`.
- the first block's statements in the target's order (grid.py over the six lines: `m4C` before `m4E = 1000`): 150.
- `if (c == NULL) return;` before `found = NULL; best = 0x7FFF;` (both go into the two branches' delay slots): 0.

From the first rewrite (2080) `prove_chain --families all` reaches 0 by itself: typed_member_slide 1045, nested_guard 150,
exit_guard_assignment_sink 0. From m2c's draft it stops at 1575. A grid of draft-or-clean per region (first block, loop,
tail) shows the library closes the first block (store_run_move) and the tail (local_width, m2c_value_temporaries_readback)
alone, but not the loop: m2c's `if (p->range != 0) { q = (s16 *)((u8 *)p + 4); do { .. q[-1] .. q[0]; q += 6; ..; p = p + 1; }
while (q[0] != 0); }` needs the cursor folded into member reads, the guarded do-while as a `for` and the `&&` split in one
step (470 -> 510, then cast_reads_narrow 0); each part alone is uphill or neutral. cursor_lockstep_fold folds only a
follower of the leader's own element type: repair request 1797960419-9293.

Failed experiments that would otherwise be repeated:

- The cursor folded into `p->member` reads but kept in the guarded do-while: 980 (the `for` matters).
- The folded `for` with the `&&` kept: 510, and the library then stalls at 221.
- Typed table reads alone on the draft (keeping its other temporaries): 2370, worse than the draft's 1575 chain end.

What is controlled evidence and what is one function:

One function. The `&&`-as-`and` and the delay-slot inits are general GCC 2.7.2 behaviour the library already has
(nested_guard, exit_guard_assignment_sink); the region grid is a controlled undo of the match.
