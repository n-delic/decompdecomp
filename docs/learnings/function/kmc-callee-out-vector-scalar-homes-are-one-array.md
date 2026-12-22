---
title: m2c's scalar homes inside a callee's out-vector are one array; the record address indexed by the counter (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 104-instruction N64 proximity check. A four-iteration loop over a global table of
0x174-byte records tests a flag byte, subtracts the object's position from the record's, multiplies the difference by
the object's 3x3 matrix into a 3-float vector (`mulMat3Vec3(in, out, mat)`) and, when the vector's z is in range and
`|x|` is small, lowers `*arg1` to a factor of z. m2c declared the out-vector as two scalars, `f32 sp20; f32 sp28;`,
passed `&sp20` and read `sp28` as z. The saved best (350) kept five dead `u8` counters an earlier search added; the
notes said every clean rewrite put the table's address in `$s4` and a second float register in the frame (0x58, target
0x50).

The rows left at 350: the target reads z with `lwc1 $f4, 0x28($sp)` after the call and keeps 200.0f in `$f20`; ours
kept `sp28` (never stored, as a scalar) in `$f20`, 200.0f in `$f22`, and the frame lacked 0x24..0x2C, so every
saved-register slot moved 8 bytes.

The source change, and the measured result (fast_judge, then the app's compile_and_diff: matched):
- From the saved best, one edit: `f32 sp20[3];`, `&sp20` -> `sp20`, `fabsf(sp20)` -> `fabsf(sp20[0])`, every `sp28`
  -> `sp20[2]`, `sp28`'s declaration dropped: 350 -> 0, dead counters and all.
- A clean rewrite (`f32 v[3], out[3]`, record pointer `p = D + off` with m2c's separate byte offset, no counters):
  271; the only rows left are the table address hoisted into `$s4`. Indexing by the counter, `p = D + i * 0x174`, is
  0 (the submitted source). A typed `Rec D[]` with `&D[i]` is 0 too.

Failed experiments that would otherwise be repeated:
- The clean rewrite as an m2c goto loop: 577. As a `for (i = 0, off = 0; ...)`: 721. `&D[off]`, `off + D`: 271.
- Only stripping the dead counters from the saved best: 1118 (they were holding the table's address out of `$s4` by
  raising the loop's insn count; the real fix is the array).
- `stack_object_value_extent` widens `sp20` to `[4]` but leaves `sp28` a scalar (352); `sp_offset_scalar_to_array`
  gives `sp20[2]` and leaves `fabsf(sp20)` on an array (does not compile). `prove_chain --families all` from the saved
  best finds nothing in 400 judged, with the pinned v0.6.716 and with a `decomprepair` built from main.

What is controlled evidence and what is one function: one function. From the clean form the library's
`counter_companion` already takes 271 -> 0. The fold of a scalar home inside an address-taken out-vector into its
element is on the repair list (1797909518-4790, an extension of `stack_object_value_extent`): a rule cannot compute the
element index from the two `spXX` offsets.
