---
title: "IDO -O2: a record initialiser's constant stores are scheduled, so m2c's order is not the source's"
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
---

A 160-instruction N64 allocator and initialiser (one allocation for a record, its rows and two matrices a row): forty
constant stores, four vertices whose texture coordinates are an image's size `<< 6`, then two count-down loops over
the rows. The game's profile is `-O1 -mips1`; the unrolled loops (`andi 0x3; negu`), `beql` and no nops after loads say
`-O2 -mips2`. The best saved under `-O1` (16534) is 10543 there; plain C from the target 2229 at the first compile.

What moved the score, on m2c's own draft (17476), judged by the app's judge:

| edit | score |
| --- | --- |
| both unrolled loops as `for (; n != 0; n--)` | 1959 |
| the second run of `0.0f` stores after the store of the loaded constant | 1304 |
| cursor, unscaled image fields and row pointer read before the stores, `<< 6` at each store, the count last | 13 |
| the rounded size written as the expression at both places, no `size` local | 8 |
| two row pointers one local, the unread locals dropped | 2 |
| the record pointer declared fifth, in its frame home | 0 |

What each target row says about the source:

- **`lh $t0; lh $t1` next to each other, then `sll $a0, $t0, 6` and `sll $a1, $t1, 6`:** the locals are the unscaled
  fields (`w = o->img->w; h = o->img->h;`) and each store has its own `w << 6`; the shift is then a common subexpression
  with an argument register. `w = o->img->w << 6` gives `lh $a0` and the shift in a temporary.
- **The scaled value in `$v0` where the target has `$a0`:** the row cursor (`$v0`) is set *before* the store run, after the
  field reads. Set in the loop's header, `$v0` is free over the stores (1375 -> 0 on hand-written C, where it was the last edit).
  Set before the field reads it is 110.
- **`mtc1 $zero` after `1.0f` and `0.5f`, and its stores in two runs with `sw $zero` between:** the last zeros are written
  after the integer zero and the loaded constant. Any order with them above gives `mtc1 $zero` first and one run.
- **`sw $t6` in the call's slot, below every local's home, and `addu $a0, $t6, $t7`:** a common subexpression spilled, not
  a local. A `size` local also takes a home and turns the sum round.
- The frame, and the one saved local's home, count the locals: six words, the record pointer the fifth declared.

Failed experiments: the vertex stores in any order (field, coordinates first or last), chained assignments
(`a = b = x << 6`, one `lh` per chain), `s16`/`u16`/`u32` locals and casts, `* 64`, and `for (i = 0; i < n; i++)` (7991: IDO counts
the unrolled loop up). Typed records and m2c's field macro are the same code here: both are 0.

Permuter: decomp-repair #4517 (`ido_countdown_remainder_unrolled_for` extended, `ido_late_zero_float_run`,
`ido_scheduled_field_reads_rewind`, `m2c_spilled_size_expression_twice`) takes the draft to 8; the library's
`merge_disjoint_temporaries` + `pointer_local_merge` + `unread_stack_scalars_drop` reach 2 only as one combined step
(`prove_chain.py --combine 10`), then `pointer_local_reuse` 0.

One function; the rows above are measured on it, the reasons are read from the output, not from the compiler's source.
