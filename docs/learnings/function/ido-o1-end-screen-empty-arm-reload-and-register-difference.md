---
title: IDO -O1 a byte global's change guard has an empty then arm, and a clamped difference keeps its register local
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 1414-instruction N64 end-of-game screen: a `switch` of drawing calls, then four similar blocks, under the project's own
profile (no change needed). The saved best scored 4622 with 346 register rows and a frame of 0xB8 where the target has
0xA8. Eight notes from earlier sessions tried array sizes and declaration orders one at a time and all scored worse.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, from the saved best, one step after another; the last source is exact in the app too:

| step | decomp-repair rule | score |
|---|---|---|
| saved best | | 4622 |
| `p + 0xE214` with `s32 *p`, written `(s8 *) p + 0xE214` (six arguments) | `word_pointer_large_byte_offset_argument` | 3122 |
| `if (L > E) { v = L - E; } else { v = 0; }`, `register u32 v` declared above a 20-byte text buffer, unread temporaries dropped | `ido_register_difference_or_zero` | 2195 |
| `if (--G == 0)` with no one-shot loop, and `if (H == b) { } else { H = b; }` | `ido_byte_change_guard_empty_then` | 0 |

- **The empty arm.** The target reads a stack byte for a compare and reads it again to store it
  (`beq $t1, $t2; nop; lbu $t3, 0xA3($sp); sb $t3`). `if (H != b) { H = b; }` stores the compare's register. A label between the
  test and the store ends the block and gives the reload: `if (H == b) { } else { H = b; }`.
- **The one missing reload moved every `$tN` after it.** In a typed rewrite it alone was 3620 -> 415.
- **The operand order.** `L > E` loads the two the other way round from `E < L`: 415 -> 0 as the last edit, 79 register rows.
- **The frame.** A `register` local still has a home at `-O1`. The search had counted its word into the array below it
  (`s32 sp84[6]` for a 20-byte buffer).

Failed experiments that would otherwise be repeated:

- Alone on the saved best, every edit but the first is worse: the frame 5277, the countdown 5147, the empty arm 5722, the
  difference 5727 (with `>` 5899).
- For the reload, in the typed rewrite: `!(H == b)`, a `(u8)` cast, `*&b`, `&& 1` and no braces change nothing (3620); the operands
  swapped 3330; `!= 0` on the comparison 1495; a one-shot loop round the call 3780. A `goto` over the store, a one-shot loop
  round the store, a `while` with a `break` and a `volatile` local give the same code as the empty arm.
- The register local left first among the declarations: 45 with the array at 5 words, 62 at 6. Not a `register`: 3977.

What is controlled evidence and what is one function:

The variants above are controlled: one source, one edit, the same judge. That the original wrote an empty arm is not
known: five spellings compile alike. The same effect on a float guard is in
`docs/learnings/finding/ido-o1-empty-then-arm-reloads-guard-operands.md`.
