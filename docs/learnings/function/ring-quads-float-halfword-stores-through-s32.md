---
title: Float products stored to halfwords go through s32 locals set at the block head
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A 257-instruction N64 display-list builder that draws a ring of quads: a `do { } while (angle < 2*pi)` loop calls
`sinf`/`cosf`, keeps the previous sine and cosine, and when the angle is not zero emits a vertex command, two
triangle-pair commands and six `Vtx` records whose `x`/`y` are `f32 * double literal` products (radii 150/140, 80/60,
220/220) stored as halfwords, with constant `s`, `t`, colour and alpha fields. SN GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb
-mhard-float`, the function's own profile (unchanged). 159 earlier attempts had stalled at 4805.

The target's tells: every `trunc.w.d`/`mfc1` sits right before its `sh` and every result is in `$v0`; the radii 140 and
80 live in `$s6:$s7`/`$s4:$s5` and are moved into `$f16` before each use (`mtc1`), 60 and 220 sit in `$f30`/`$f24`, and
each 150 is loaded from its own 4-aligned double right before its use (two separate 150 objects in `.rodata`). Those
doubles are GAS `li.d` literals: the 150 constant was hoisted by loop.c, got no register (six float pairs and two even
GPR pairs were taken), and reload rematerialised it at each use, so each use made its own literal.

The source change, and the measured result before and after (scores, the judge used):

All `fast_judge.py` (the app's judge-worker), confirmed with `compile_and_diff`:

1. The saved best read the six doubles as `extern f64 D_...` and staged every conversion through one shared `s32 t`.
   Rewritten plainly with double literals (`ps * 150.0`, `angle += 0.314159`, `< 6.28318`) and direct field stores:
   13996 (15606 with `x` and `y` as non-struct stores). The literals give the target's allocation shape, but every
   conversion bunched up after the multiplications.
2. `(s32)(ps * 150.0)` for all twelve stores of the 15606 source: 2370 (from 4805 saved). Without the cast, `(s16) d` is
   `fix:SI` into a new pseudo plus a `subreg:HI` move, which combine folds into one insn setting `(subreg:SI (reg:HI))`;
   sched.c's `birthing_insn_p` only boosts an insn whose destination is a plain REG set once, so the conversions were
   never placed by their stores. With the cast the fix sets a REG, sched1 launches it right before its store, local-alloc
   gives every result `$v0`, and the shorter float lives leave `$f18` free for the angle's double, so global.c gives the
   call-saved registers exactly the target's assignment.
3. `y` through the struct field, `x` through `*(s16 *)gVtxCursor` (a non-struct store at offset 0, which is what makes
   cse reload the cursor once after the first `x`): 270. Only the preheader order differed.
4. The twelve conversions written as `s32` locals at the head of the `if` block, in vertex order, and the stores reading
   them: 0. loop.c moves a loop's invariant constants to the preheader in the order it meets them; with the conversions
   first it meets 140, 80, 60, 220 before the `t`/colour/alpha constants (0x400, 0x7F7F, 0x7FFF), which is the target's
   preheader order (with the casts in place the field constants of vertex 0 came first).

decomp-repair `float_store_int_locals` (families `float_store_int_cast` and `float_store_int_locals`) writes steps 2 and
4: the cast at every float store into a narrow integer field, and one `s32` local per store set at its block's head.
Run on the source before step 2 (literals, `x` through `*(s16 *)`, `y` through the field; 15331), its cast child judged
270 and its locals child 0.

Failed experiments that would otherwise be repeated:

- `y` written as a non-struct store (`*(s16 *)((s32)p + 2)`, `((s16 *)p)[1]` is in-struct by the PLUS rule in
  `expand_expr`): 2370 vs 270 for the struct field.
- `x` through the struct field with the casts: 10802 (the cursor is not reloaded after the first store).
- The field constants as locals set before the loop (`tc = 0x400;` ...), before or after `angle = 0.0f`: 270, the
  explicit sets come before loop.c's moved constants.
- Earlier sessions' shared `t`, per-vertex f64 staging and the extern doubles: 4805 and up.

What is controlled evidence and what is one function:

One function, verified by the app's judge (matched). The `birthing_insn_p` rule is read from sched.c in the installed
`sn64-gcc-2.7.2-source`; the step from 15606 to 2370 changed only the casts, so it is controlled for this function.
