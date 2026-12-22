---
title: IDO -O2 loop unrolled twice (odd pass, then pairs) is one for loop, its records updated through members, the list pointer read before the count
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 127-instruction N64 routine that walks a list of 0x40-byte nodes and, where a `u16` flag is set, adds a vector to the
translation row of two matrices of the node (the second scaled by `16.0f`). The target tests `andi $v1, $a2, 1`, does one pass
alone (`addiu $a3, $zero, 1`), then steps the counter by 2 with the loop's body twice, and ends on `bne $a3, $a2`. The saved
best wrote exactly that as C (`if (n & 1) { ... } do { i += 2; ... ... } while (i != n);`) and stood at 3565 under the
range's `-O2 -mips3 -32`, 2965 under `-mips2`. `beql` with no `dsll32; dsra32` after the `lhu` is `-mips2`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, then the app: 0, under `-O2 -mips2` (from an exact `compiler_experiments` trial). Written from the
assembly on typed records it was 95 at once, and 0 with the first two statements swapped:

```c
node = arg0->model->nodes;          /* before n: the last 95 -> 0 */
n = arg0->model->count;
for (i = 0; i < n; i++) {
    if (node->flags & 2) {
        m = &node->mtx->m[3];       /* node->mtx read again for each matrix, no local for it */
        m->m[3][0] += d->x; ...
        m = &node->mtx->m[2];
        m->m[3][0] += d->x * 16.0f; ...
    }
    node++;
}
```

The same steps from the saved best (`o = e->p; v = (M *)(o + 0xC0); v->x = *(f32 *)(o + 0xF0) + d->x;`), under `-mips2`:

| edit | score |
|---|---|
| saved best | 2965 |
| the loop re-rolled, fences kept | 2605 |
| re-rolled, fences opened | 5685 |
| and the reads as members (`v->x += d->x`), `o` kept | 5685 |
| re-rolled, setup loads swapped, `o` written out at every read, no members | 3250 |
| re-rolled, `o` written out and the reads as members | 325 |
| and the list pointer read before the count | 0 |

The exact source under the old `-mips3 -32` profile: 645 (a `dsll32; dsra32` pair after each `lhu`).

decomp-repair: `unrolled_pair_loop_for` (#4275) re-rolls the loop, `repeated_block_order_swap_one` (older) swaps the two loads
(95 -> 0, 325 -> 300 -> 0). The cached pointer written as member updates is on the repair list: a rule has no guard that
says an offset is a base plus a member's offset.

Failed experiments that would otherwise be repeated:

- From the 95: the locals' declaration order, `node++` in the `for` header (either order), a `while`, a block-local `m`,
  `-O3`: 95. The node's start in the `for` header after `i = 0`: 110. A `model` local for `arg0->model`: 300 to 315. A second
  pointer local for the second matrix: 540. `node[i]`: 2600. No `m` local, the whole path at each update: 8205.
- `o` loaded again before the second record instead of written out: 4050.
- `-mips1`: 2690.

What is controlled evidence and what is one function:

One function, exact bytes. That the order of the two setup statements alone moves the loop's registers (`$v0` and `$a2`
exchanged in 19 rows, the loads' own order unchanged) was measured on otherwise identical source, on the typed form and on the
offset-cast form. Why uopt numbers them so is a hypothesis.
