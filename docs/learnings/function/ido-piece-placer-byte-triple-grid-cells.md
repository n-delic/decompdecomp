---
title: IDO -O1 piece placer: a grid of 3-byte cells written as records, five edits exact only together (565 -> 0)
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 195-instruction N64 routine (IDO 5.3 `-O1 -mips1 -G 0`) that tests four cells of a 10-wide grid, then writes them:
two loops over a piece's four x and four y offsets, and an `if`/`else if` with three calls between them. A cell is 3
bytes. The saved best (565) had the target's instructions and frame, 61 register rows and one `addu` out of place. It
read cells as byte sums from a `u32` base, `*(u8 *) (G + (x + 2 * (y * 5)) * 3)`, and staged values through the one
pointer local. Seven earlier sessions had looked for the cause in the first loop's index temporary alone.

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py` (the app's `judge-worker`), confirmed by `compile_and_diff` (matched, linked bytes
identical). All 64 combinations of six edits were scored; the first five are needed, alone and together:

| Edit | Alone |
| --- | --- |
| first loop's read as `((Cell *) G)[x + y * 10].kind` | 595 |
| the call's cell read as a `Cell` member | 565 |
| that cell's address in the pointer local first, `c = &cells[..]; f(ids, c->c);` | 755 |
| the second loop's staged `p = G; p = p + sum;` as `p = &cells[x + y * 10];` | 600 |
| the second loop's coordinates x then y, x not staged through the pointer | 740 |
| all five | 0 |

The best four score 125. The sixth, the offsets as `struct { s8 x[4]; s8 y[4]; }` members, changes nothing on this
source, whose reads already cast the pointer (`*((s8 *) p + i)`).

A rewrite straight from the assembly with those records got there faster: 195 at once, 20 with the call's pointer, and
0 with the offset record. There the offsets were `p[i]` and `p[i + 4]`, and four `addu` had the counter first.

Decomp-repair rules (RetroReversing/decomp-repair#4069): `byte_triple_grid_cell_records` (the five edits as one child),
`element_member_argument_pointer` (195 -> 20) and `register_base_subscript_decay` (20 -> 0).

Failed experiments that would otherwise be repeated:

- The row left as `2 * (y * 5)` or `(y * 5) * 2` inside the record subscript: 365. It has to be `y * 10`.
- For `p[i]` with the base first: `*(p + i)`, `*(p + i + 4)`, `(p + i)[4]`, `*(&*p + i)`, `*(i + p)` and
  `p[(s32) i]` all stay at 20. `(&p[0])[i]`, `(p + 0)[i]`, `((s8 *) p)[i]`, `*((s8 *) p + i)` and the record's
  `->x[i]` are all 0.
- The second loop's y before x in the clean rewrite: 790 against 195.
- Every family of the pinned library on the 20-point source: 477 children, none better.

What is controlled evidence and what is one function:

One function. The `p[i]` result agrees with the controlled probe in `ido-list-builder-byte-counters-record-index.md`
(a cast on a global base makes IDO load it first) and extends it to a pointer in a `register` local, where
`(&p[0])[i]` does the same without naming the type. That the extra node in the expression tree is the reason is a
hypothesis.
