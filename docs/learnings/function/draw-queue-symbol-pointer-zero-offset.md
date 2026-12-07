---
title: A draw-queue walker 1310 -> 0, a global array's pointer kept in a hoisted register by a zero index
kind: function
compiler: sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 336-instruction N64 draw-queue walker: a `do { } while` over a sorted queue, a `switch` on each item's kind, three
display-list command runs (`*dl` cursor), and in case 0 three colour bytes stored to a global byte array through a
pointer (`la $s4, D_...` hoisted into the preheader after the loop's constants, `sb $v0, 1($s4)`). Saved best 1310
under the function's own profile (sn-n64-272-0001, same flags); 565 under the 0004 assembler.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py --toolchain sn-n64-272-0001-as0004`, then a `compiler_experiments` trial applied with `suggest`:
- profile sn-n64-272-0001-as0004 (the brief's "closer attempt"): 1310 -> 565.
- `static u8 *const rgb = D_...` (loaded with `lw`) as a pointer in a register, stores in a `do { } while (0)`: 340;
  two levels: 265.
- `loadTransformMatrix(mesh)` (the copy the target passes): 260.
- `D_800CD9F0` read once before the loop as `adjust` -> the literal `40.0f` (rodata float, read with `read_data`): the
  `add.s` operand order follows (a loop-hoisted constant is a newer pseudo than the load).
- `void **dl = &gfxCursor;` per case block instead of one before the loop, so loop.c moves its `la` with the case's
  constants (preheader order): 270.
- the colour pointer as `(RGB *)((u8 *)D_80132850 + zero)` with `zero = 0;` before the loop and one
  `do { } while (0);` around its three stores: 0.

Why the last step (gcc 2.7.2 sources, sn64-gcc-2.7.2-source): beside its stores cse folds `(plus p 1)` into
`(const (plus SYM 1))`, and loop.c's single-use replacement folds the one `(mem p)` left. Set before the loop or at
its top, the pointer is a REG_EQUIV constant: local-alloc.c doubles its live length, global.c gives it no register and
reload substitutes the symbol (and loop.c moves it first, before the constants). An index cse cannot see makes the
expander load SYM into a non-user register, which loop.c moves from where it stands (after the case's constants, the
target's order); combine folds the zero afterwards. The `do { } while (0)` adds loop depth to the pointer's references
so it outranks the four hoisted command constants for `$s4`. decomp-repair `symbol_pointer_zero_offset` emits the
combination as one child (2000 -> 0 from the pointer-beside-its-stores form; the offset alone 360).

Failed experiments that would otherwise be repeated:

- the pointer set at the loop top (moved first, then unallocated: 1835), before the `if` in case 0 (user variable in a
  maybe-never block, not moved: 715), right before the stores with or without wrappers (folded: 2010, 1760);
- the colour stores in an inline helper taking the pointer (integrate substitutes the constant: 2280);
- reading `D_800CD9F0` inside the loop (not hoisted across calls: 1192);
- `gfxCursor` written directly in the command macro (every access folded: 12610);
- a zero index set beside `i = 0` (leaves `move $v1, $zero`: 100); `&((RGB *)SYM)[zero]` (a stack slot for the
  product: frame +8, 24).

What is controlled evidence and what is one function:

One function. The scaffolding the match relies on: the always-zero `zero` index and the `do { } while (0)` around the
colour stores.
