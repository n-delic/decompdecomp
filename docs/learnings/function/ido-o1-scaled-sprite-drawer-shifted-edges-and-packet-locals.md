---
title: "IDO -O1 scaled sprite drawer: (x + 1) << 2 for an exclusive edge, a || guard for one reload, a pointer local per packet"
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 1112-instruction N64 drawer that loads a clipped part of a sprite and draws it scaled (15 parameters, a display list
through `Gfx **`, a `switch` on the pixel size twice, 52 packets), IDO 5.3 `-O1 -mips1 -G 0`. The saved best, 5878, had one
packet pointer for everything and `s32 tmp[50];` to size the frame. Two matched siblings in the same file have a pointer
local for each packet and shifts on their exclusive edges.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge`, then the app's `compile_and_diff` (0). In this order, from the saved best:

| edit | score |
|---|---|
| `((x + 1) * 4)` -> `((x + 1) << 2)`, `* 2` -> `<< 1`, 18 sites | 5878 -> 468 |
| the inner `if (w > 0 && h > 0 && ..) { BODY }` as `if (w <= 0 \|\| ..) return; BODY` | 468 -> 168 |
| `default: return;` in the first `switch` (the target's dispatch ends `b` to the epilogue) | 168 -> 158 |
| one function-level pointer per packet, the pad array dropped | 158 -> 238 |
| the unread `n` dropped from the scalars' list | 238 -> 9 |
| the scalars declared in the order they are set (`w0, w1, sw, h, v`) | 9 -> 0 |

1. **The product is distributed, the shift is not.** `(x + 1) * 4` compiles to `sll $t8, $t2, 2; addiu $t5, $t8, 4`,
   `(x + 1) << 2` to `addiu $t8, $t2, 1; sll $t5, $t8, 2`. An SDK tile or rectangle macro on an exclusive edge is the
   second. The one spelling was 5400 of the 5878 points, because each site renumbers the temporaries after it.
2. **A single `lw` where the target has `move $t0, $t7`** at the `switch` right after `if (G != sw)`. The guard's label is
   far above it, yet the guard form alone gives the `move`; how ugen gets there is unexplained. `!(A && B ..)` with
   `return;` scores the same as the negated `||` form.
3. Every row left at 158 was a stack offset: 52 pointers at 0xD0 down to 0x04, in the order of the packets.

decomp-repair #4564 has the rules `incremented_operand_scale_shift`, `ido_if_tail_conjunction_guard_return`,
`switch_missing_default_return` and `declaration_list_first_set_order`, and lets `unmentioned_scalar_locals_drop` take one name out
of a list. The pointer split is the library's `local_web_split`, once the pointer is declared at function level (it was in an
inner block) and the pad is gone: on the repair list, since that needs Rust.

Failed experiments that would otherwise be repeated:

At the one-row stage (300: the `lw` for the `move`), with no effect: the comparison's operands swapped, a cast on the
`switch` operand, the guard's tests as nested `if`s, the whole condition with comma assignments, `goto` out of the first
`switch` to a label in the `else`. Earlier sessions resized `tmp[]` (47, 53, 56: 5984) or moved it above the scalars (5898).
`prove_chain.py --families all` found no step from 5878 in its first 400 variants of 1785.

What is controlled evidence and what is one function:

One function, verified by the app's judge. Each score is the row's edit alone on the source of the row above, same compiler. IDO
has no source: what ugen remembers across a label is inferred from the output.
