---
title: IDO -O1 record rows off a field typed `s32 **` land four times too far; tables stored through their own address
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 774-instruction N64 stage loader (walks 0x38-byte records up to a sentinel, loads their images, then fixes up a few
tables), IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. The saved best was 17220 after 199 attempts,
though it looked right: it was a wrong program. `F(p, s32 **, 0x124) + i * 0x38` steps an `s32 *`, so ours scaled with
`sll 3; subu; sll 3; sll 2` where the target has `sll 3; subu; sll 3`. Earlier notes read those rows as "the element
offset is computed in another order" and tried spellings of the product (`i * 7 * 8`, an offset local: all worse).
Three of its sentinel loops also never ended once they found their record.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`; the final source was confirmed with the app's `compile_and_diff` (0, no profile change).

| edit (decomp-repair rule) | alone (from 17220) | in this order |
|---|---|---|
| the field read as `s8 **`, and `F(q, s32 *, 8) + i * 8` as `F(q, s32 **, 8) + i * 2` (`m2c_word_pointer_row_byte_base`) | 10430 | 10430 |
| `loop: { .. } if ((i & 0xFF) < n) { goto loop; }` as a `for` (`guarded_label_block_count_for`) | 17340 | 8965 |
| the outer record walk as a `for` (`guarded_label_block_row_walk_for`) | 17220 | 8905 |
| the sentinel scans as `for` with a `break` (`sentinel_scan_else_step_for_break`) | 15700 | 7075 |
| the string table as `((u8 **) T)[i][j]` (`byte_string_table_cast_rows`) | 16830 | 6685 |
| invented symbols at 4, 8 and 0xC as `*(s32 *)((s8 *) T + 4)` (`neighbour_symbol_store_base_offset`) | 13280 | 2635 |
| the three stores in the target's order (`table_literal_stores_ascending`) | 17060 | 2455 |
| four stores far into two tables written off the table, one of which the draft had lost (repair list 1797960928-76c2) | not measured | 0 |

The two halves of the first row are each worse alone (18355 and 17850).

The shortest route was the matched function just after it in the file, which walks the same records: its field macros
and `for` loops, applied to this one from the assembly, gave 1015 on the first try and 0 on the second.

Failed experiments that would otherwise be repeated:

- `(s32 *) arg2 + (i * 2)` with the parameter itself declared `s32 *` and read through `*(s32 *)((s8 *)(arg2 + (i * 2)) + 4)`:
  1015, registers only, since the scaled index is added before the pointer. The parameter declared `s32` and cast at
  the use is exact, and so is `arg2[(i * 2) + 1]` on an `s32 *`. `&arg2[i * 2]` inside the same macro stays at 1015.
- A chain over all library families from 2455 (400 judged variants) reached 2205 and stopped.

What is controlled evidence and what is one function:

Each row above was measured by applying its rule to the C before it. One function; the rule that a store through a
table's address (`addiu $r, $r, %lo(T); sw $v, 0x4($r)`) needs the table's own symbol in the C, not a symbol of the
stored word, held at every such store in it.

For next time: when a row's index is right but one `sll 2` too many follows it, check the pointer type the product is
added to before trying other spellings of the product.
