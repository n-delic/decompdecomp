---
title: m2c's two cursors beside a counter were the parameter and its first member indexed, with the temp in the store (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 27-instruction N64 leaf of a racing game that writes three midpoints, `node[4 + i] = (s->a[i] + s->b[i]) * 0.5f`,
then hands the node to a callee and clears the pointer. `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, the project's
profile (unchanged). The target keeps the parameter in `$s0`, walks it and `*arg0` with two `addiu 4` cursors beside a
counter (`slti $v0, $a1, 3`), and reloads `*arg0` for the call. m2c wrote the two cursors (`var_v1 = arg0`,
`var_a0 = *arg0`, read through `M2C_FIELD(q, f32 *, K)`) and a `temp_fv0` for the product, and stepped the `void **`
`var_v1` by 4, which is 16 bytes in C: its step is in bytes, as its `M2C_FIELD` offsets are. The saved best (210) had
"fixed" that with a fenced `s32` step of 1 byte, an unfaithful program.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge (`fast_judge.py`), from m2c's draft:

| edit | score |
|---|---|
| draft | 780 |
| only the `void **` step corrected (`var_v1 += 1`) | 630 |
| that + the temp inlined into the store | 630 |
| only `var_a0` indexed (`M2C_FIELD(var_a0, f32 *, 0x10 + i * 4)`), `var_v1` kept | 330 |
| only `var_v1` indexed (`M2C_FIELD(arg0, f32 *, 4 + i * 4)`), `var_a0` kept | 630 |
| both indexed, temp kept (do/while or `for`) | 330 |
| both indexed and the temp written in the store | 0 |

A plain rewrite was exact at once: `typedef struct { f32 *node; f32 a[3]; f32 b[3]; } S;`, `p = s->node;
for (i = 0; i < 3; i++) { p[4 + i] = (s->a[i] + s->b[i]) * 0.5f; }`, then `pushActiveNode(s->node); s->node = NULL;`.
loop.c makes the two `addiu 4` cursors itself from the index form; the temp, a separate statement, moves the `swc1`
before the `slti` (the 330's only rows), and in the store it comes after, as in the target.

From the 330 state the library's `assignment_at_use` gives 0 (decomprepair 0.6.1125). The cursor step has no family:
`cursor_base_index_loop` takes one `q += K` cursor read as `q[k]` only; repair request 1797906949-bdf3 asks for several
cursors read through `M2C_FIELD`, in one child.

Failed experiments that would otherwise be repeated:

- The same index form written as a `for` with the m2c cursors kept: 980. A pointer-walk rewrite with a typed `f32 *q`
  stepped beside `p`: not exact (the counter takes `$a0`, the cursor starts at `arg0 + 0x10`).
- The library (pinned 0.6.716, `prove_chain --families all`, 400 judged): 780 -> 180 -> 60 with fence families, no
  further. The current 0.6.1125 on the draft: best child 535 (`do_while_goto_loop`).
- The function's notes suggested the `-O1 -fschedule-insns -fschedule-insns2` profile (120 for the saved best): not
  needed; the project's own `-O2` is exact with the plain source.

What is controlled evidence and what is one function:

One function. The edit table is a controlled one-edit-at-a-time measurement on that function with the app's judge.
