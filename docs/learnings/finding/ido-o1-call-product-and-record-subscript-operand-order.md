---
title: IDO -g3 -O1 operand order of a call's float product, a chain's last subscript and a float zero argument
kind: finding
compiler: IDO 7.1 / IDO 5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-22
families: ido_float_call_product_operand_first, ido_chain_last_subscript_commute, ido_prototype_float_zero_register_argument, chained_store_repeat_value
---

What the function (or case) looked like and the exact compiler and flags:

Five N64 menu and HUD functions of one racing game (1187 to 2231 instructions). Each per-function profile is
`-g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, with ido-7.1 for three and ido-5.3
for two. The drafts were m2c output, with every access through `M2C_FIELD(p, T *, off)`.

The source changes, and the measured result before and after (app judge, `fast_judge`, exact bytes at the end):

- **Call times a field.** A float field set from a call's result times another field,
  `x = (f32) (sinf(a) * p->k);`, went in the prologue with `swc1 $f20/$f21`, a frame 8 bytes larger, and
  `mov.s $f20, $f0` after each `jal`. Written `x = p->k * sinf(a);`, the target's `mul.s $ft4, $fv0, $ft3` straight
  after the call came back: 3255 -> 1210 for four such products. Commuting the sum inside the argument,
  `(D48 + D4C)` -> `(D4C + D48)`, gave the last 70. The rule is `ido_float_call_product_operand_first`.
- **A chain's last subscript.** A chain of HUD record bytes,
  `T[c*3 + d][0x20] = T[c*3 + d][0x21] = T[c*3 + d][0x22];`, needed only its last (first-read) subscript written
  `T[d + c*3][0x22]`: 715 -> 0. This is the shape `ido_chain_last_subscript_commute` had for `.member`; it now takes
  constant subscripts too.
- **A float zero in an argument register.** `addiu $a1, $zero, 0x0` before a `jal` is a float 0.0f; an integer 0 is
  `move $a1, $zero`. Declaring that parameter `f32` gave 200 -> 0. The rule is
  `ido_prototype_float_zero_register_argument`.
- **Typed member arrays.** An index sum through `M2C_FIELD(arg0 + i*8 + j*2, s16 *, 0xE3A)` beside a read of
  `T[i][j]` rebuilt `i*8` and `j*2` for the store. As a member array of a struct type, `((S *) p)->E3A[i][j]`, the
  two scaled indexes are computed once and shared: 1140 -> 715. With `arg0` typed as the whole record struct, a
  1838-instruction function went 3845 -> 0. This is queued as a repair: a rule cannot invent the struct.
- **Chained literal stores.** `a = b = 0x808003;` through two record fields makes IDO -O1 reload the word it just
  stored. Two separate stores keep the literal in one register and `move` it: 4225 -> 0 together with naming a
  function pointer. `chained_store_repeat_value` covers it.
- **One line under -g3.** Under -g3, statements on one source line can still be scheduled together. A HUD colour macro,
  `#define SET_GRAY(r, v) (r).c[2] = (v); (r).c[0] = (r).c[1] = (r).c[2]`, reproduces the target's interleaving of
  four record colour sets with the following float stores. A non-constant value is a single chain,
  `c[0] = c[1] = c[2] = v;`, which shows as `andi $s0, $s1, 0xFF` and no reload.
- **Double literals.** The double literals of `(a + b) * 3.1415 / 180.0` must be named externs (`extern f64 D_...;`).
  As literals, the judge reported `.rodata+0xF0 where the ROM's code has no address`. This is the known
  literal-double judge problem.

Failed experiments that would otherwise be repeated:

- Spelling the index sum as `&arg0[...]`, `((s8 *) arg0)[i + off]` or `M2C_FIELD(&arg0[i], ...)`, or reordering its
  terms, all stayed at 3935. Only a struct type moved it.
- `&D_80094708.b` (a struct member) and `D_80094708 + 4` both gave `addiu $a0, $a0, 4`. The target folds the offset
  into `%lo(sym+4)`, which came from declaring the symbol at that address (`D_8009470C`).

What is controlled evidence and what is one function:

The three rules were checked against these functions with the library's `propose`. On the C before each fix, each
gave a child equal to the hand fix, scoring the same, and on the matched C each gave none. The cause of the
`$f20` save (the call result held across the reload of the base pointer) is an observation from five functions,
not checked in the compiler.
