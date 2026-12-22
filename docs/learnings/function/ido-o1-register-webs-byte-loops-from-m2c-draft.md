---
title: an IDO -O1 recursive move search, exact from m2c's draft once every var_sN is a register local and its goto loops are byte `for` loops
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: a 429-instruction N64 routine of a puzzle game's computer player. It tries every piece,
column and rotation, drops the piece row by row, reads a 4x4 square into a byte grid on the stack and calls itself. The
saved best stood at 26528 after about 150 attempts. It had become a wrong program on the way: the inner and the outer
counter of the grid loops were one variable.

Written once from the target's assembly on the model of its matched caller (`register u8` counters, `for` loops, byte
arrays, a 3-byte cell record), the first compile judged 90. The last edit was the cell's address: `&D[i]` on
`extern Cell *D` adds the index first (`addu $s6, $t8, $t9`); `&((Cell *) D)[i]` on a pointer declared another type, or
the element of a record's array member, `&D->e[i]`, adds the base first (90 -> 0 either way; `D + i` stays at 90).

The same from m2c's draft, by rules alone (decomp-repair PR #4573), each step on top of the one before:

| step | score |
|---|---|
| m2c's draft | 31709 |
| `m2c_saved_register_webs_register_locals`: `var_s0`, `var_s0_2` .. `var_s0_6` are one `register u8` | 12587 |
| `m2c_masked_byte_counter_loops_for`, one nesting level a step, six steps | 4938 |
| `m2c_frame_byte_fields_named_arrays`: `M2C_FIELD((sp + i), u8 *, 0x58)` is `sp58[i]` | 4211 |
| `register_locals_saved_register_order`: declarations in `$s0..$s6` order | 3981 |
| `register_locals_above_stack_locals`: the register locals' homes fill the frame's top | 3040 |
| `remainder_test_implicit_nonzero`: `(f(..) % 4) == 0` is `!(f(..) % 4)` | 2790 |
| `m2c_refinement`, `reload_temp_inline`, `inferred_record_layout`, `byte_row_product_subscript_base_first` | 90 |
| `byte_triple_grid_cell_records`: the cell pointer as `&((Cell *) D)[i]` | 0 |

What each decides at -O1:

- IDO -O1 keeps a local in a saved register only when it is declared `register`. m2c names its locals after the
  target's registers, so every `var_sN` and `temp_sN` of a draft is a `register` local, and the numbered webs of one
  register are one local. This one edit is worth more than the 150 attempts were.
- `(x % 4) == 0` is folded to `andi; bnez`; `!(x % 4)` keeps the sign fix-up (`bgez; andi; beqz; addiu -4`). The
  callee's return type (`u8` or `s32`) changes nothing here.
- `(s8) (1 << n)` stored in a byte array costs `sll 24; sra 24`: drop the cast (1715 -> 640 near the end).
- Byte fields read as `*(u8 *) ((s8 *) p + 1)` put the loaded byte first in `counter + byte` sums; a record's named
  member puts the counter first (640 -> 490).

No difference: m2c's `if (..) { loop: .. goto loop; }` for the row loop with its two calls, against the `while` it is
(the same instructions); unused `block_N:` labels.

For the next stalled -O1 function: judge m2c's own draft with the register rule before tuning a searched best. The best
here scored 5181 less than the draft, and the draft was 19122 better after one step.
