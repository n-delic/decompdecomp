---
title: IDO 5.3 -O2: a matrix concatenation's frame blocks are records with named members, not scalars or constant-indexed arrays
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 193-instruction N64 function: nine products of three vectors into one 3x3 float matrix, the transposed vectors into a
second, a call that multiplies the two into a third, a 4x4 matrix copied to the frame and nine three-product sums written
back. Its profile was `-O1 -mips1` (saved best 7475, 1378 under `-O1 -mips2`). The target is `-O2 -mips2`: `$a1`..`$a3` are
used where they arrive with no home stores, and no `nop` follows an `lwc1`.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge under `-O2 -mips2`, from the saved best (27 `f32 spXX` scalars, the call passing one address); the exact source
was confirmed by the app's own trial.

| state | score |
|---|---|
| saved best | 17160 |
| the two dropped arguments passed (`addiu $a1, $sp, 0x90`, `addiu $a2, $sp, 0xB4` before the `jal`) | 16377 |
| the scalars as three records of nine floats | 7049 |
| both | 90 |
| both, the nine product stores in the target's rising `off($sp)` order | 26 |
| all, and the two odd sums written like the other rows (`c0 * t.m0 + c1 * t.m4 + c2 * t.m8`) | 0 |

An independent draft with `f32 a[3][3]` locals and a `{ f32 m[4][4]; }` record, every subscript constant, had the target's
instructions and scored 420: float registers, and the operands of each sum in another order. Named members for the 4x4
record alone gave 370, for the three locals alone 420, for both 0.

decomp-repair rules `constant_matrix_elements_named_members` (420 -> 0) and `dot_product_operands_uniform` (26 -> 0). Requested
from the builders: float members and dropped stack-address arguments in `stack_argument_records` (17160 -> 90), and
`store_target_order` for frame stores (90 -> 26).

Failed experiments that would otherwise be repeated:

- The array draft with other groupings: `p + (q + r)` and `r + (p + q)` 180 each, factors swapped 431. All that time the
  sums were right and the addressing was wrong.
- Any of it at `-O1 -mips1`: the record form scored 12166 and the exact source 12324, both worse than the wrong 7475. A score
  under the wrong `-O` level ranks these backwards.
- `prove_chain --families all` from 420, 90 and 26: stopped at 340, 48 and 4 after 300 to 400 judged variants, one operand
  swap or one moved statement at a time.

What is controlled evidence and what is one function:

One function. Array element against named member is controlled on it (the same source with only that spelling changed, the
two halves separately and together). That IDO orders the operands by how each is addressed is a reading of the result, not
traced in the compiler.
