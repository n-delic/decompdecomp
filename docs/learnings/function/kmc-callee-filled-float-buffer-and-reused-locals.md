---
title: A stack buffer a callee fills with floats, a scale and a mode kept in reused locals, and member updates written value first (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 287-instruction N64 physics step, the project's own profile `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. It unpacks a
3x3 `s16` matrix into a stack buffer with a matched callee (`unpackS16Matrix(src, dst)`, which writes nine `f32` at
`dst + 0 .. 0x20`), scales the matrix's second row, adds it to several `Vec3f` members of a large record and, in a
4-iteration loop, to two `Vec3f[4]` arrays (copying one into a third), takes a cross product with a table-indexed
`Vec3f[4]` member, rotates it through two matched matrix-vector calls, and adds the result to another table-indexed
member. The frame is 0xA0: `f32 mat[9]` at 0x10, `f32 v[3]` at 0x38, `f32 w[3]` at 0x48, declared in that order.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`), scoring version 2. The saved best was m2c-shaped at 2442; a typed rewrite from the
target was the start, then one named edit at a time:

| edit | score |
|---|---|
| saved best (`M2C_UNK sp10; s32 sp1C[4];`, read as `sp1C[k] * scale`) | 2442 |
| typed rewrite, `car->p.x += v[0];` form | 5415 |
| every update written value first, `car->p.x = v[0] + car->p.x;`; the copy into the third array per float member | 240 |
| the later factor assigned to the `scale` variable itself (it lives in `$f20`, which the target reuses), not a new `f` | 145 |
| the mode `*data & 0xF` held in an `s32`, not `s16` (an extra `move` goes) | 45 |
| the mode held in the loop counter `i` (it takes `$a0`, the target's register) | 30 |
| the last three updates `force[D[a->i]].x = w[0] + force[...].x` | 0 |

From the saved best alone: `s32 sp1C[4]; M2C_UNK sp10;` declared as `f32 sp10[9];` with the reads re-indexed by
their `lwc1` offsets takes 2442 to 1265 (six `cvt.s.w` rows and the frame's 0x10 go); `pointer_byte_offset` then fixes
the `u16 *` + 4 that the target adds as 4 bytes (1115), and `prove_chain --families all` goes on by itself (250 when
its caps stopped it). The retype is on the repair list; `narrow_widening`, `float_local_merge` and
`cfg_integer_lifetimes` find the 240 -> 30 steps; decomp-repair #4334 extends `add_assign_operand_order` to member
and array lvalues for the last one.

Failed experiments that would otherwise be repeated:

- From earlier agents' notes: `sp1C[8]` (2566), `sp10[9]` beside `sp1C[4]` (2582, frame 0xB0), `s32 *sp1C = &sp10[2]`
  (2911); the `-O1 -fschedule-insns -fschedule-insns2` profile (5050). The buffer's element type, not its size, was
  the problem.
- `car->force[...].x += w[0]` and `= w[0] + ...` are not the same code here: the compound form loads the field first.

What is controlled evidence and what is one function:

One function. The value-first spelling and the reused locals are measured on it only; the register reasons (`$f20`
reused for the second factor, `$a0` shared by the counter and the mode) are read from the target, not from the
allocator's dumps.
