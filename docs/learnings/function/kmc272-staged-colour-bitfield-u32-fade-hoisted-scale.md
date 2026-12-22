---
title: A fading colour packed into a bit-field record, a float-to-unsigned fade and a hoisted scale (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 131-instruction update in an N64 racing game, built with KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the function's
own profile, unchanged). It does three things:
- counts a free list;
- computes a scale `2 * count / 100 + 2` once;
- walks an active list. For each node it converts `(255 - shade) + (now - t) / scale * 255` to an unsigned (`c.le.s` with
  2^31, `bc1tl` with the subtract in its slot, `or` with `0x80000000`). Below 255, it packs a colour word on the stack with
  `lw; and; or; sw` per byte, clamps its low byte with `lbu 0x1B($sp); sltiu 0xC1`, and passes `&colour` to a call.
  Otherwise it recycles the node.

The target hoists `0x80000000`, `0xFFFFFF`, `-0x100`, `255` and `2^31` into `$s2..$s5`/`$fs0` before the loop (frame 0x50).
Both list walks use `$s1`.

The source change, and the measured result before and after (scores, the judge used):

Isolated judge (`fast_judge.py`, the app's judge-worker), confirmed with `compile_and_diff`. Saved best 3561, m2c draft
3897. A typed rewrite was exact at the first compile:

```c
typedef struct { u32 r : 8; u32 g : 8; u32 b : 8; u32 a : 8; } Color;
...
scale = 2.0f * count / 100.0f + 2.0f;
node = gActiveNodeList;
while (node != NULL) {
    fade = (255 - node->shade) + (gGameTime - node->time) / scale * 255.0f;   /* u32 fade */
    if (fade < 255) {
        color.r = node->obj->r; color.g = node->obj->g; color.b = node->obj->b;
        color.a = 255 - fade;
        if (color.a > 0xC0) { color.a = 0xC0; }
        func_800D1B8C(node->obj, 4, NULL, -2, &color, 0);
        node = node->next;
    } else { next = node->next; recycleListNode(node); node = next; }
}
```

From the m2c draft, four edits, each needed (every three-edit subset stays at 490 or above):

| edit | alone | the other three | all four |
|---|---|---|---|
| B: the staged word masks as a `u32 : 8` bit-field record, `unksp1B` read as `.b3` | 2766 | 611 | 0 |
| C: m2c's float-to-unsigned if/else as `v = (u32) f;` | 3232 | 1242 | 0 |
| S: the loop-invariant scale in a local before the loop | 1805 | 1982 | 0 |
| M: one walker local for both list loops (`var_s1`/`var_s1_2`) | 3627 | 490 | 0 |

Without S, GCC 2.7.2's loop pass leaves `0x80000000` and `0xFFFFFF` in the loop, so every saved register and the frame
differ. Without M, the free-list walk runs in `$v0` rather than `$s1`.

Failed experiments that would otherwise be repeated:

- Putting m2c's word masks back into the exact source (`w = (w & 0xFFFFFF) | (r << 24); ...`, `(u8) w > 0xC0`): 1400.
  The read-modify-write through a bit-field is what gives the target's registers.
- Putting m2c's two conversion arms back (`if (f >= 2^31) { v = (s32)(f - 2^31) | 0x80000000; ok = v < 255; } else ...`):
  1242.
- `while` against m2c's `if { do .. while }`, and `if (fade < 255)` against a flag local, change nothing.

What is controlled evidence and what is one function:

One function. Library state for each step:
- B: decomp-repair rule `stack_word_staged_byte_inserts_bitfield` (#4425).
- M: `register_name_merge`, `pointer_local_reuse` and `paired_pointer_declarations` each give it, exact from C+B+S.
- C: `float_to_u32_collapse` misses m2c's `(u32) (s32) f` low arm. `arm_identical_tail_sink` then
  `unsigned_conversion_repairs` reach it, but the sink alone is neutral. On the repair list.
- S: `loop_invariant_expression_hoist` hoists only integer expressions. On the repair list.
