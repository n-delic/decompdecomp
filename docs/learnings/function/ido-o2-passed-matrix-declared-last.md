---
title: IDO -O2, stack rows only: a passed matrix is declared after the scalars, whose homes sit above it
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

A 42-instruction N64 scene-node walk: it builds a matrix on the stack, sets two flag bits of the node and calls itself
for each child with that matrix. The project's profile was `-O1 -mips1`, where the saved best stood at 1932. The target
keeps both parameters in saved registers (`move $s0, $a1` in the prologue) and saves no parameter home, which is `-O2`.
The attempts under `-O2 -mips2` that other agents had noted stopped at 90.

**Symptom at the end:** three stack rows, `addiu $sp, -0x98` for the target's `-0x80` (twice, prologue and epilogue) and
`addiu $s3, $sp, 0x30` for `0x28`.

**Fix (the app's judge, from the saved best under `-O2 -mips2`):**

| step | score |
|---|---|
| the saved best, unchanged | 223 |
| the `volatile` casts on the flag reads dropped (`volatile_cast_unpin`) | 113 |
| the second update as `flags \|= 0x10` (`unsigned_guarded_or_compound`) | 3 |
| `s32 sp28[22];` moved below the two scalars declared after it | 2 |
| `sp28[16]` instead, where it was | 1 |
| both | 0 |

Under IDO the scalar locals reserve frame homes at `-O2` as well, in declaration order from the frame's top, though each
lives in a register: two scalars declared after the array put it 8 bytes too high, and an array sized to fill the frame
counts their homes twice. The frame here is 0x28 for the saved registers and arguments, 64 bytes of matrix and 24 bytes of
scalar homes. A plain rewrite on a typed node record with two scalars, `s32 pad[4]` and `f32 mtx[16]` last is also exact,
and is what the app recorded; without the pad it is 2 (the frame is 0x70). So the 16 bytes are unused locals whose real
names and types the bytes don't tell.

decomp-repair rules `ido_local_array_declared_last` and `ido_passed_word_array_matrix_size` (its PR #4264) make the last
two edits, each of which improves the score alone, in either order.

**Did not help:** `sp28[18]` in place of `[22]` with the `volatile` casts kept (223, like `[22]`). Earlier notes: `[16]` and
`[18]` with the array still above the scalars, and `register` on the counter (90 to 92). Moving or retyping the flag temporary
changed nothing there. No other family of the app's library improves the 3 or the 2 (every child of each judged, 409 distinct sources).

One function; the frame homes of register-allocated scalars at `-O2` are measured here by the judge's offsets, not read in
IDO's source.
