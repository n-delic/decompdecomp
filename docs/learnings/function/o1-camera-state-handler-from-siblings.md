---
title: a 2042-instruction -O1 camera state handler written from its matched siblings (one call with a ?: argument, eye locals split per block)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1
evidence: verified
date: 2026-12-02
---

What the function looked like: an N64 racing game's per-racer camera/state handler (2042 instructions, frame 0x200,
every `$s` and `$fs` register saved). Two matched neighbours (1494 and 1733 instructions) share most of its blocks: an
eye position from `__sinf`/`__cosf` of a yaw and pitch, a chase-distance clamp with inline `sqrtf`, `guRotateF` /
`guMtxCatF` / `guMtxXFMF` for the up vector, and the lap-finish tail that spawns result objects. The project's profile
was -O2 and the saved best (an m2c draft) scored 169323; every neighbour was built at -O1.

The source change and measurements (app judge, `fast_judge --replace-flags='-G0 -mips3 -mgp32 -mfp32 -O1'`):
- plain C from the assembly, the neighbours' structs and blocks copied: 5672;
- an unused `f32 lookDir[3];` after the four matrices (the neighbours' template; the target's frame is 16 bytes
  larger) and the three rotations of the second state read into float locals before the `guRotateF` calls instead of
  passed as loads: 2143;
- the nested `switch` on a byte had cases 0, 3, 4 and 2 (a compare tree, no jump table), and `f32 rotY;` declared
  above the spilled `u16` locals (reload numbers spill slots by declaration order: `declaration_front` finds it): 515;
- `func_801D65BC(mode == 5 ? 0x11 : laps == n ? 5 : 0x10);` for an `if`/`else if`/`else` of three calls: the target
  has one `jal` with `$a0` set on three paths: 115 (decomp-repair `call_chain_ternary_argument`, new);
- the second eye update's Y and Z in locals of their own while the first update and case 1 share `eyeX/Y/Z`: 0.
  `call_result_local_product` (splitting `eye = __sinf(..) * dist;`) reaches 0 from 115 as well, by the same lever:
  global.c's priority order of the eye coordinates (`$f30`/`$f28`/`$f26`).
Applied as a per-function profile through a `compiler_experiments` trial and `suggest`.

Failed experiments that would otherwise be repeated: fresh locals for both later eye updates (1305: the case-1 pseudos
lost their float registers to a spill into `$s3`), three distinct sets (1305), merging the eye chains into one
expression (1235-2420), declaring `eyeY` before `eyeX` (no change: not a tie).

What is controlled evidence and what is one function: one function. The chain from the 515 source was checked with the
library's families (prove_chain: nothing among 5854 children merged the calls before the new family; with it the
child scores 115 and the existing family closes it).
