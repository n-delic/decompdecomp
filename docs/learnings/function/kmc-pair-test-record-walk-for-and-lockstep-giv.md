---
title: a record walk m2c drafts with a lockstep giv pointer and a frame-array cursor is a plain for over the records with an indexed inner loop (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 car-versus-car corner test, 185 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's
profile, unchanged). It walks every record after the parameter up to a table's end (`other = car + 1; other < end;
other++`, record size 0x8B4), skips inactive ones, sums the squared position difference over a local `f32 d[3]`,
and when the two radii overlap transforms each car's four corners into the other's frame (two loops of four calls).
The target keeps `&d`, `&v`, `&p` in `$s7/$s6/$s5` and 5.0f in `$f20`, all hoisted above the outer loop, one counter
in `$s1` for all three inner loops, and a second pointer `$s2 = other + 0x810` that loop.c made.

The source change, and the measured result before and after (scores, the judge used):

m2c's draft (the saved best, 2457) had: the outer loop as a `goto`, `var_s3` set twice around the `if`, the giv
`var_s2 = arg0 + 0x10C4` with every `other` field read off it at -8, -4, 0, -0x160, 0x2C, the squared sum as a
`char *` cursor over `sp18` beside a counter, three counter variables, and `s32 sp38` for a 3-float out buffer.
A typed rewrite (a `Car` record with `corners[4][3]` at 0xE8, `radius` at 0x6B0, `pos[3]` at 0x808, `mat[9]` at
0x814, `active` at 0x83C; `for (other = car + 1; other < D_8012FD80; other++)`; `for (i = 0; i < 3; i++) sum += d[i]
* d[i];`; one `i`; `f32 p[3]`; `(u8) isPointInBounds(...)`) was exact at the first judge.

Edit ladder from the draft (app judge-worker; leave-one-out from the exact state):
- the giv folded into fields of the record pointer: 2396 without it (the largest step);
- the frame-array cursor as `d[i]` in an index loop: 1260 without;
- the guarded do-while walk as a `for` with the step in its header: 360 without (the skip of an inactive record is
  then `beql ...; addiu $s3, $s3, 0x8B4`, where the do-while gives `beqz` and a separate step);
- one counter for the three loops: 200 without;
- `sp38` as a 12-byte array (frame 0x78): 22 without;
- the missing argument `func_80080C74(arg0)`: no change.

Library coverage: `delay_slot_duplicate` drops the duplicate `var_s3` set, `explicit_loop_backedge` makes the
do-while, `stack_object_extent`/`stack_object_size` size the array, `register_name_merge` merges the counters (each
child judged 0 from the state that lacked only it). New: rule `guarded_walk_do_while_for` (decomp-repair #4335) for
the `for`. Queued: the giv fold off a shared base (repair request 1797940498-c122, extends 1b56) and the frame-array
cursor walk as an index loop (1797940498-9908).

Failed experiments that would otherwise be repeated:

prove_chain from the draft with every family stopped at 1672 within its 400-variant cap (delay_slot_duplicate,
explicit_loop_backedge). `cursor_lockstep_fold`, `lockstep_pointer_fold`, `counted_loop_shapes`,
`pointer_walk_index` and `loop_tail_step_into_for` make no useful child on these states. An earlier agent's note
looked for an extra 8-byte slot to grow the frame: the missing bytes were the 3-float out buffer and the hoisted
pointer that needed `$s7`.

What is controlled evidence and what is one function:

One function; each step is measured alone and in the leave-one-out set against the exact source with the app's
judge-worker, and the match is recorded by the app.
