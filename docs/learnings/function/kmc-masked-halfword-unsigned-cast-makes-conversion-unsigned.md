---
title: An unsigned cast on a masked halfword field shifted down makes every int-to-double conversion unsigned (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 372-instruction N64 track probe (KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2). It unpacks a packed vertex six times:
each coordinate is `(s16 << 5) + 5-bit fraction` taken from a shared `u16` word (`& 0x7C00 >> 10`, `& 0x3E0 >> 5`, `& 0x1F`),
converted to double and scaled by 1/32 (`mtc1; cvt.d.w; mul.d; cvt.s.d`). Then it transforms the probe point into the
segment's frame (two matched callees), tests it against a convex polygon's edges in a loop, and for some segment types
repeats the test for a second point. m2c's draft wrote the fractions `(u32) (M2C_FIELD(p, u16 *, 6) & 0x7C00) >> 0xA`.

The source change, and the measured result before and after (scores, the judge used):

- Dropping the `(u32)` from every such fraction: m2c's draft 7761 -> 2761 alone (exact judge, `fast_judge`). The masked
  field is a non-negative `int` either way, but with the cast the sum is `unsigned` and GCC converts it with the unsigned
  ladder (`bgezl` and an `add.d` of 2^32 after each `cvt.d.w`). Without it GCC still shifts with `srl`. decomp-repair rule
  `narrow_field_mask_shift_unsigned_cast_drop` (PR #4716).
- The rest was a typed rewrite from the target: a vertex record (`s16 x, y, z; u16 lo;`), a macro per coordinate written
  `VTX_X(v) * 0.03125` (a double literal: GCC keeps it in `$fs1` across the calls, so the target's two equal constants
  are literals, not globals), m2c's split stack array (`u16 sp30; s32 sp32;` and `M2C_FIELD((sp + i * 2), u16 *, 0x2E)`)
  as one `u16 runSegs[16]` (the next home is the `$s0` save at 0x50), the edge loop as `for (i = 2; i < count; i++)`
  with `u32` counters (`sltu`). That scored 250 at the first compile.
- 250 -> 200: the two edge-loop floats declared `prevZ` before `prevX` (register order follows declaration order on a
  priority tie; library `priority_tie_declaration_order`).
- 200 -> 0: the last two tests `if (y <= *dist) return 0; if (y < 0.0f) return 0; return 1;` joined into one
  `if (y <= *dist || y < 0.0f) return 0;` that falls into the function's shared `return 1;`. Separate returns gave the
  first test an annulled `bc1tl`; the target has `bc1t` with the `v0 = 0` in a plain slot (library `shared_return`).
  `prove_chain --families all` from the 250 rewrite reaches 0 by itself with those two families.

Failed experiments that would otherwise be repeated:

- `if (!(y <= *dist)) { if (y < 0.0f) return 0; return 1; } return 0;` 200; `return !(y < 0.0f);` after the first test
  750; `if (y > *dist) return !(y < 0.0f);` 950; `if (!(y <= *dist) && !(y < 0.0f)) return 1; return 0;` 660.
- Writing the loop-end steps `prevX = ..; prevZ = ..;` in the other order instead of swapping the declarations: 210.
- From the draft, no library family rebuilds the split stack array (phantom_stack_array_retarget, scratch_frame_array,
  frame_gap_scaffold, stack_array_extent and others: no child better); repair request 1797980550-cfc4.

What is controlled evidence and what is one function:

The cast drop is controlled (the same draft with only that edit, ten sites, one child, judged). The two last steps are
one function each, reproduced by the library's families. That a masked `u16` shifted down still compiles to `srl`
without the cast is observed here, not traced in the compiler source.
