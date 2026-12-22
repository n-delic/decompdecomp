---
title: IDO -O1 word-read call arguments copied into their slots with swl/swr are two-halfword records passed by value
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 164-instruction N64 function that swaps a player's two panels, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul`. The saved best was 7465 after 92 attempts, with a 0x60 frame and five saved registers (target 0x50 and
three). The target fills argument slots with `lwl $at, 0xE($s2); lwr $at, 0x11($s2); swl $at, 0x8($sp); swr $at,
0xB($sp)` and then loads `$a2` from the slot; the best passed `*(s32 *)(p + 0xE)`, one `lw`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`; the final source was confirmed with the app's `compile_and_diff` (0).

| edit (decomp-repair family) | alone (from 7465) | in this order | without it |
|---|---|---|---|
| the word reads as `{ s16 x, y; }` records, the three callees' parameters typed (`word_read_pair_arguments_by_value`) | 2778 | 2778 | 6927 |
| a search's one-use address local written inline (`pure_temp_inline`) | 7660 | 1641 | 1102 |
| `x + (x * 3)` as `x * 4` for a table offset (`split_multiple_sum_fold`) | 7550 | 619 | 1020 |
| `b = arr[-(s32) i]; q = b + 0xA48;` as one pointer (`offset_base_folded_into_pointer`), then the function's earlier one (`merge_disjoint_temporaries`) | 6847 | 279, 6 | 619 |
| the register locals first, an unused word, then the two locals passed by address (`addressed_pair_below_register_locals`) | 7465 (the word only) | 0 | 6 |

"Without it" for the first row also leaves out the calls written as record-returning ones. The shortest route was a
rewrite with typed records from the assembly: `h(p, f(&x), g(&x), ...)` with record-returning `f` and `g`, `&arr[1 - i]`
and an early `return` gave 6 on the second try, and the unused word gave 0.

Failed experiments that would otherwise be repeated:

- Typed rewrite with the body in `if (active) { ... }` instead of `if (!active) return;`: 990 with everything else
  right. The label after the `return` makes ugen reload the parameter.
- `f(&sp38, x); g(&sp3C, x);` with the pair's locals and the nested record-returning calls give the same instructions,
  so the bytes don't say which the source had.
- `arr[-(s32) i] + 0xA48` and `arr[1 - i]` compile the same.

What is controlled evidence and what is one function:

One function, one edit at a time. The unused word above the pair is scaffolding: the frame has a hole there that no
instruction names, and a fourth register local that never got a register would leave the same one (hypothesis).
