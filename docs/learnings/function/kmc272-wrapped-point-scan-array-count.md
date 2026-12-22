---
title: A wrapped point-list scan whose count is a separate copy for the wrap test (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 leaf of 123 instructions, gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`, 16-byte frame. It walks a list of
`Vec3s` points with a wrapped index (`j & -(j != count)`: xor, sltu, negu, and) and an `s16` counter started at -1
(the entry test folded to `li $v0, 1; beqz $v0`). Against row `arg0` of a 0x50-byte float table it keeps the nearest
point, a side sign from a dot product (`f32 v[4]` on the stack, as in its matched neighbours) and breaks when the
side flips inside a radius. The target loads the count once before the loop and keeps a copy of it
(`move $t2, $v1`) for the wrap test, while the loop's exit test reloads it each pass.

The source change, and the measured result before and after (scores, the judge used):

m2c's draft (4600) has `unset_*` placeholders for the loop-carried values (the previous distance and side, the best
index), the rotated loop under `if (1 != 0) { loop_2: ... }`, and `var_a2 & 0x8000` for `i >= 0`. A rewrite in the
matched neighbours' style (their `Vec3s`, row table and `f32 v[4]`) judged 415 at once. The last two edits, fast_judge
(the app's judge):

| edit | alone | together |
|---|---|---|
| count declared `extern u16 D[]` and read as `D[0]` (as the neighbours declare it), every read | 120 | 0 |
| both loop starts in the `for` header, `for (i = -1, j = 0; ...)` (`i = -1; j = 0; for (;` too) | 295 | 0 |

With a scalar `extern u16 D` the count's hoisted load and the exit test's reload are one register (`xor $a0, $v1,
$a0`); read through the array the wrap test gets a separate copy (`xor $a0, $a0, $t2`). Hypothesis: the array
reference is a MEM_IN_STRUCT read, so loop.c and cse treat it differently from the scalar; not checked in the
compiler source. `j = 0; for (i = -1; ...)` with the array scores 120: the order of the two starts decides the
`addiu $a2, -1` / `move $a1, $zero` order.

From the 415 rewrite the library reaches 0 alone (`prove_chain`: `unsized_extern_array` 120, then
`for_init_to_declaration` 0). From m2c's draft it stalls (3320 at the 400-variant cap). Two repair-list requests:
loop-carried `unset_*` placeholders assigned where the target writes their register (4600 -> 4515), and
`byte_sign_test`'s halfword child, which drops a parenthesis when `!(v & 0x8000)` is one `&&` conjunct (the fixed
child: 4600 -> 4410).

Failed experiments that would otherwise be repeated:

- Wrap spellings (`if (j == D)`, `D == j`, the ternaries): identical instructions.
- The tail's `j++; prevD = d; prevSide = side;` in any order, a `while` loop, `prevD = d` in the `for` header (355):
  no help.
- A count local `n = D;` used by the wrap test (`u16`, `s32`, `s16`, any position): 475 to 695.
- `(s16) D` in the wrap test: 605.

What is controlled evidence and what is one function:

One function. The scalar-versus-array count is measured on it alone (each alone and together, above); the library's
`unsized_extern_array` already offers the array form.
