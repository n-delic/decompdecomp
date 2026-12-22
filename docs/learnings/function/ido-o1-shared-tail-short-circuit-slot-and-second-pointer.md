---
title: IDO -O1 a tail reached by goto from both ways out of an if is written once after it; an || value has a slot below the locals; a register pointer's reads name the pointer the source used
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 357-instruction N64 puzzle game's computer player that picks a move, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul` (the function's own profile). The saved best stood at 2214 with 89 differing rows: 12 extra instructions, a
frame of 0x68 for 0x60, and register rows nearly everywhere. Earlier notes all went after the frame first.

The source change, and the measured result before and after (scores, the judge used):

Written again from the target with typed records the function scored 170, and 0 with one comparison mirrored (the app's
`compile_and_diff`). Reduced afterwards to edits of the saved best (`fast_judge.py`):

| Edit | Alone (2214) | All the others in place |
| --- | --- | --- |
| the tail `L: S` / `goto L` / `else { S }` once after the `if` | 849 | 1655 -> 0 |
| `*(s32 *)((x + y * 10) * 3 + (u32) G)` as a 3-byte record's first member | 2094 | 330 -> 0 |
| `f(p[5], q[1], ..)` with `q = p + 5` as `f(q[0], q[1], ..)` | 1914 | 300 -> 0 |
| `v = D[2] < x;` as `v = x > D[2];` | 2100 | 170 -> 0 |
| `G[G[K1] * 0xA48 + K]` as a record element `((R *) G)[G[K1]].b[K]` | 2189 | 110 -> 0 |
| `register s32 v = (A < B) & 0xFF` as `register u8 v = A < B` | 2396 | 30 -> 0 |
| `w = A; if (w == 0) { w = B; } G = w;` as `G = A \|\| B;` | 2398 | 28 -> 0 |

- **The frame came last, not first.** The last two edits are the frame: a short circuit's value lives in a slot IDO makes
  below every declared local (`sw $t5, 0x40($sp)` under locals at 0x44..0x4F), and a `register` local has a home of its
  declared width. Each alone is worse than neither (5 -> 30, 5 -> 28; together 0). With `w` kept, declaring it last
  instead of first is exact too.
- **A temporary pair (`$t6`/`$t7`) exchanged from the function's first comparison on** is that comparison's operand order;
  every later temporary rotates with it, so 34 rows were one edit.

decomp-repair #4174 has all seven as rules (`goto_shared_tail_after_if`, `byte_triple_grid_cell_records`,
`derived_pointer_first_element_read`, `assigned_relation_operand_mirror`, `byte_row_subscript_record`,
`masked_comparison_byte_register`, `or_flag_local_to_short_circuit`); a greedy chain of them takes the saved best
2214 -> 849 -> 529 -> 229 -> 115 -> 5 -> 0.

Failed experiments that would otherwise be repeated:

- For the row's `addu`: `(G + i * K)[C]`, `(&G[i * K])[C]` and `((u8 *) G)[i * K + C]` all keep the product first (110).
- `register u8 v` with the `& 0xFF` kept: 905 (a second mask).
- Dropping `w` alone, or moving the byte locals above it alone, from the saved best: worse, as earlier agents noted.
- None of the library's 240 children of the saved best (0.6.1127) improved it.

What is controlled evidence and what is one function:

One function, verified by the app's judge; the edits one at a time on the same compiler and flags. That the short
circuit's slot always lies below the declared locals is a hypothesis from this output; IDO's source is not public.
