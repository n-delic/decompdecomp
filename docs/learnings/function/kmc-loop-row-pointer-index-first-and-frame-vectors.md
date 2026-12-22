---
title: a loop's row pointer summed index first as integers, a callee's output vector and a bit-field colour word (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 172-instruction N64 racing-game routine that places a part between two of a racer's
record points. It takes the difference of two 12-byte rows of a record table (indices `arg2 | 1` and `arg2 & 2`), adds
a height difference from a second table, normalises the vector into a second frame array (`vec3Normalize(d, n)`), then
in an `s16` loop of three writes each component of row `arg2` and that point minus and plus half the normal into the
object, adds 0.8 to two of them, and packs a colour (`0x80/0x3A/0`, ...) byte by byte into a word on the stack before a
call.

The source change, and the measured result before and after (app judge and `fast_judge`, the same scores):

- Saved m2c best: 1211. Frame `0x48` against the target's `0x58`, every saved-register row off by 0x10.
- `s32 sp28;` passed as `&sp28` to `vec3Normalize`, whose output the loop reads at `sp18 + 0x10 + i * 4`, is `f32 n[3]`
  (alone 1211 -> 1040; the stray third argument m2c kept, a leftover `$a2`, changes nothing either way).
- A clean rewrite on that frame (typed row records, the colour word as `struct { u32 r : 8, g : 8, b : 8, a : 8; }`
  with `c.r = arg3 ? (arg3 == 1 ? 0x80 : 0x3A) : 0;` per byte): 785 with m2c's byte arithmetic in the loop, 475 with
  the row pointer `rec->pts[arg2].v` set inside the loop body (loop.c hoists it) and its element read once into a
  local; set once before the loop and read twice it was 1935.
- The row pointer as byte arithmetic, `(f32 *)((char *)rec + arg2 * 12 + 0x6C)`: 280. Then as the integer sum with the
  index first, `(f32 *)(arg2 * 12 + (s32)rec + 0x6C)`: the target's hoisted sum is
  `addu $v0, $v0, $s0; addiu $a1, $v0, 0x6c`, ours `addu $s0, $s0, $v0; addiu $s0, $s0, 0x6c`. A pointer sum keeps the
  pointer as the `addu`'s first operand whatever the written order, and global.c's preference for the first operand put
  the row pointer in the dying base's `$s0`. With the integer sum it takes `$a1`, and `&n[0]` moves to `$a2` (280 -> 255,
  or 25 -> 0 after the next step).
- `s16 b = arg2 & 2;` (the second row index, `s32` before): the `andi` moves below the first row's sum and the two
  indices swap `$a0`/`$a2` (255 -> 0; `u8` is exact too). `masked_local_narrow` finds this one by itself.

Library: `masked_local_narrow` (pinned) gives the narrow index; the index-first sum is the second site of the rule
`pointer_sum_integer_term_first` (decomp-repair #4249). From the 280 source the library chain reached 25 and then
judged all 1175 children of the 25 state with no improvement before that site existed; its child is the match.
From the saved best itself the pinned library's chain (`prove_chain --families all`) went last_use_shift_in_place,
inferred_record_layout (`sp28` as `char[0x10]`), stack_object_extent, reread_temporary_inline, allocation_lever and
commute_factor (m2c's integer row sum, index first) to 295, then no child of 2064 improved: what was left was only the
colour word, m2c's `w = (w & 0xFFFFFF) | (r <<= 0x18); ...` with the word and the mask in each other's registers.
Written as `struct { u32 b0 : 8; u32 b1 : 8; u32 b2 : 8; u32 b3 : 8; } w;` with one member per statement it is 0 from
there (and 316 straight from the saved best): rule `stack_word_byte_inserts_bitfield` (decomp-repair #4252).

Failed experiments that would otherwise be repeated:
- `arg2 * 12 + (char *)rec + 0x6C`, `&(arg2 * 12 + (char *)rec)[0x6C]` and the struct subscript all compile to the
  pointer-first `addu` (280).
- The literal folded into the pointer, `(arg2 * 12) + (s32)((char *)rec + 0x6C)`: 205.
- The two index statements in the other order (`b` before `a`): 380. Declaration types of `a` (s32/u32/s16) and the
  form of `d[1] += ...` change nothing.

What is controlled evidence and what is one function: one function, each step measured alone and together with the
app's judge; the operand-order reason (pointer operand first in a pointer sum, global.c's copy preference to the
first operand) is read from the dumps' register choice, a hypothesis not checked against the compiler source.
