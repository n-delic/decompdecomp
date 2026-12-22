---
title: IDO -O1 an LZ1X-1 compressor (hash probe, literal run, match lengths) is exact from the published shape, its stack homes the published declaration order
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 425-instruction N64 compressor, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. The saved best stood at 13539
after many runs, m2c's draft reshaped by a search: gotos, one condition full of commas, and two wrong programs (a cursor reset at
the loop's top, a zero-byte run that never lowered its count). How to know the library from the listing: a hash of four bytes,
`sll 6; xor; sll 5; xor; sll 5; xor`, times 33, `srl 5; andi 0x3FFF`; a second probe `andi 0x7FF; xori 0x201F`; distances compared with
`0x801`, `0x4001` and `0xC000`; a literal run compared with 4 and `0x13`, `addiu -0x12`; steps of `-0xFF`. The caller then writes the
trailing literals and `0x11, 0, 0`. That is LZO's LZ1X-1 (minilzo).

The source change, and the measured result before and after (scores, the judge used):

Written from the algorithm's published structure, macros expanded: 0 at the first compile (`fast_judge.py`, then the app's
`compile_and_diff`). The stack homes from the top were the declaration order: input cursor (`register`), output cursor, input
end, limit, literal start, dictionary; in the loop's block the match pointer (`register`), distance, length, hash index; then
the inner blocks' locals; then six words for the values of the last compares.

What each part is worth, undone alone in the exact source:

| Undone | Score |
| --- | --- |
| `if (m[3] != *p++ \|\| m[4] != *p++ \|\| ...)` as one `if (..) goto` a byte | 5141 |
| the hash in one expression, staged in a local | 2639 |
| the run length `register` | 2035 |
| `if (p - run > 0)` as `if (p > run)` | 1360 |
| `len = p - run;` in two statements | 1041 |
| `MARK \| ((off & 0x4000) >> 11) \| (len - 2)` in another order | 995 |
| `*s == *p` turned round | 520 |
| no local for the end in the match's extension | 511 |
| the end declared after the match pointer | 388 |
| the block's locals at the function's top | 46 |
| integer parameters instead of a pointer and a length | 5 |

No change: `(x & 7) * 4` for `<< 2`, `p -= 1` for `--p`, `(off = p - m, off == 0)` for `(off = p - m) <= 0`, the dictionary read by byte offset.

The compares with a side effect are the telling idiom: IDO `-O1` keeps each as a value (`xor; sltu $t4, $zero, $t4; bnez $t4`), the
first two in registers and the rest at the frame's bottom (`sw $t9, 0xc($sp)`), which looks like stored flags and is not.

decomp-repair #4500's ten rules and `unmentioned_scalar_locals_drop` take the saved best 13539 -> 12239 -> 11926 -> 11921 -> 11277 -> 10925 ->
10660 -> 3075 -> 1810 -> 1483 -> 116 -> 0 (`literal_run_signed_length_block_locals`, `postinc_verify_ladder_or_chain`,
`integer_start_length_pointer_sum`, `marker_or_order_high_bit_then_length`, `repair_phase_local_rejoined`,
`hash_probe_comma_guards_goto`, `loop_entry_cursor_before_for`, `distance_register_pointer_home`,
`staged_byte_hash_one_expression`, `match_extend_limit_block_locals`, then the locals).

Failed experiments that would otherwise be repeated:

- Tuning the saved best by registers and fences: earlier runs stayed at 13459 to 13772. The largest step (10660 -> 3075) is a
  declaration in its home's place, together with the cursor's start moved out of the loop.
- The same edits applied in another order rise on the way (the loop's start first: 14706), so a search that only goes down needs
  the order above.

What is controlled evidence and what is one function:

One function, verified by the app's judge; the table is one edit at a time on the exact source with the same compiler and flags.
