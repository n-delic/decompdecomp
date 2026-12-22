---
title: m2c's offset and pointer cursors beside a counter, and the loop-invariant pointer local they pass, written off the counter together (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 121-instruction N64 racer setup routine (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's profile): it
copies a 3x3 matrix into the record, transforms a centre point by it, then runs a four-pass loop that transforms two
vector tables by the matrix, adds the position and clears per-slot words and halfwords. The target keeps eight saved
registers busy in the loop: three byte offsets stepped by 0xC (`addu $a1, $s1, $s5`: an offset added to the record),
pointer cursors stepped by 0xC, 4 and 2, and the counter in `$fp`; the matrix pointer sits in `$s0` for the two calls
before the loop and is spilled to `0x24($sp)` and reloaded before each call inside it. m2c's draft writes all of that
back as cursors (`var_s4 = 0x74; ... var_s4 += 0xC;`, `var_s3 = var_s2; var_s0 = var_s2; ... var_s3 += 2;`) and the
matrix as `temp_s0 = arg0 + 0x324; ... sp24 = temp_s0;`.

The source change, and the measured result before and after (scores, the judge used):

Scores are the app's judge (`fast_judge.py`, confirmed with `compile_and_diff`).
- Saved best (m2c's goto form) 2354; m2c's do/while form 6064.
- Every cursor written off the counter (`M2C_FIELD(arg0, f32 *, 0x254 + i * 0xC)`, `arg0 + 0x284 + i * 0xC`,
  `M2C_FIELD(arg0, s16 *, 0x670 + i * 2)`), `&sp10` with unset `sp14`/`sp18` as `f32 sp10[3]`, and the matrix written
  `arg0 + 0x324` at each use: 20 (a `for` and a do/while give the same code). With the pointer local kept: 1190. The
  pointer local inlined but the cursors kept: 3711. Neither edit helps alone.
- The last 20: the two three-float copies (`pos2 = pos`, `prev[i] = cur[i]`) written x, y, z rather than m2c's y, x, z
  (`same_line_store_reverse`, which the library finds by itself): 0.
- A typed rewrite (a record with `Vec3f wheel[4]` etc., `&r->wheel[i]`) behaves the same: 1230 with `f32 *m = r->mtx;`,
  40 with `r->mtx` at every use, 0 after the store order.

Why, as a hypothesis not checked in the compiler's source: a user pointer local set once before the calls is one pseudo
live across the whole function, so it takes a saved register for the loop too (and pushes another value out). Written
as `arg0 + 0x324` at each use, cse makes the pre-loop sum its own short pseudo (in `$s0`, which the loop's cursor then
reuses) and loop.c hoists the loop's copy as a new invariant that reload spills to the stack, which is the target's
`sw $s0, 0x24($sp)` and `lw $a2, 0x24($sp)`.

Failed experiments that would otherwise be repeated:

- The library from the saved best (prove_chain `--families all`): `stack_run_array` 1920, `parameter_read_scope` 1520,
  `fence_edge_in` 1300, all scaffolding; from the typed 1230 it chains `run_weight_scope`, `scoped_pointer_capture` and
  `same_line_store_reverse` to 35 and stalls there (877 children): a scope capture is a stand-in for the missing inline.
- No cursor-indexing family fires on m2c's form (`stepped_induction_index`, `counter_derived_offset`,
  `cursor_base_index_loop`, `lockstep_cursor_index` and six more: no child), and no pointer-local inline fires on a
  parameter's member (`array_pointer_local_inline`, `element_pointer_direct_index` want a global). Repair request
  1797938435-ad92 asks for both in one child.
- Earlier agents' hand-written loops with explicit cursors scored 5275 and 4825.

What is controlled evidence and what is one function:

One function. The two-edits-together result was measured on two spellings (m2c's `M2C_FIELD` and a typed record), with
the same 1190/1230 versus 20/40 split, so the pointer-local inline is not an artefact of one spelling.
