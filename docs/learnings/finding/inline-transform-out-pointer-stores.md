---
title: inline transform out pointer stores
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

A 677-instruction N64 camera update (SN GCC 2.8.1, flags above). It transforms a vector by a global 3x3 matrix three
times. Each time the target stores the second and third results through a register that holds the stack array's
address (`addiu $v1, $sp, 0x10; swc1 $f1, 4($v1); swc1 $f3, 8($v1)`) and the first straight off `$sp`. The products
interleave by column. Later code reads the array back from the stack.

The source change, and the measured result before and after (scores, the judge used):

- A `static inline void xform(CameraVec *in, f32 *out)` helper that reads `in->x/y/z` into locals first and then
  writes `out[0..2]`. Calling it on the three transforms took a clean rewrite from 13705 to 8410 (fast_judge and the
  app agree). A block-scoped `{ f32 *out = sp10; f32 x = v.x; ... }` gives the same code as the helper. The input
  locals matter: reading `in->x` in each row gives other products.
- Applied alone to m2c's source (the stores through a block-scoped pointer, nothing else), it scored 14196 -> 13456.
  This is the decomp-repair family `local_array_store_run_pointer` (RetroReversing/decomp-repair#2837).
- Also in this function: an `a = b = 0.0f` chain keeps 0.0 in `$f0` (`swc1 $f0`), while separate `= 0.0f` stores give
  `sw $zero`. A chain stores the rightmost target first. Angle wraps written as `x -= d; if (x < 0.0f) x += 360.0f;`
  on the member fixed the registers that a temporary `r` did not. Together with a statement-order grid the function
  reached 7020.
- The float constants are `lui 0x21; lwc1` reads of an unrelocated overlay pool at 0x20DD60. `read_data` can't read
  it (the segment isn't loaded). Find the values by searching the ROM for the pool's bytes. The first six floats are
  the initializer of a local `{ {0,0,1}, {0,0,0} }` struct, copied as one aggregate.

Failed experiments that would otherwise be repeated:

The first transform's block (camera stores after it) is still off by about 36 rows. In the target its adds run
round-robin and the `x * 30.0f` for `pos.x` comes late. Ours makes that chain critical. None of these moved it below
7020:
- statement order (a hill climb and a 6-line grid)
- `do { } while (0)` fences around each part
- row order inside the helper
- operand order (`out.x * 30.0f + pos.x`)
- chains that merge `rot.y`/`rot2.y` or all the zero stores
- `pos = player.pos; pos.x += ...`
- absolute `*(f32 *)0x20DD7C` reads for 50 and 30 (7235)

What is controlled evidence and what is one function:

One function. The family's gain (14196 -> 13456) is measured. The helper-equals-block equivalence was checked by score
and instructions on two of its transforms.
