---
title: IDO 5.3 -O3 colours leaf values in first-appearance order; a loop-local tested by an empty if takes $v1, and empty ifs on both sides of a block keep a parameter's register out of it
kind: finding
compiler: ido-5.3 -O3 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: controlled
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

An N64 C++ object's update method (130 instructions, a leaf, `ido-5.3 -O3 -mips2 -G 0 -non_shared -Xcpluscomm
-Wab,-r4300_mul`): a trail of 12-byte vectors shifted one slot down in a `for (i = n - 1; i > 0; i--)` loop
(`a[i] = a[i - 1]`), then an inlined static `vec_add(&a[i], &origin)`. The target keeps `i` in `$v0`, `i * 12` in
`$a2`, the copy's address in `$a3`, and has an extra `move $a1,$a3` before the add (a dead copy of the inlined
helper's parameter that as1 keeps). The app's best draft had `i` in `$v1` (the helper returned its `dst`, and uopt
forbids `$v0` in a block that reads an inlined return) and no `move` (1275 under the old profile, 185 under 5.3).

How uopt's allocator picks here (read from the raw `regs.L` listing, `decompnet.app.ido_stages`):

- In a leaf function the candidates are coloured in the order they first appear in the ucode, and each takes the
  first free register of `$v0 $v1 $a0-$a3 $t0-...`; an argument tries the register it arrived in first.
- A range's forbidden set is every register used in any block it is live in, so what matters is which earlier-coloured
  value is live in the same basic block.
- `if (x) {}` costs no instruction but is a use: it keeps `x` live up to that point and splits the block.

The source change, and the measured result before and after (scores, `fast_judge` with ido-5.3 -O3, then
`compiler_experiments` EXACT and `suggest`):

1. Helper made `void` (no inlined return, `$v0` free for `i`) and an extra unused parameter `p` assigned
   `p = &a[i];` before the call, with `if (p) {}` at the loop top and after the copy: the dead `p` copy is the target's
   `move $a1,$a3` (185 -> 45). Only `i * 12` (`$v1`, wanted `$a2`) and the copy address (`$a2`, wanted `$a3`) left.
2. A loop-local `s16 r = obj->count;` as the loop body's first statement, tested by `if (r) {}` after the copy: `r`
   first appears before `i * 12`, takes `$v1` for the copy block, so `i * 12` goes to `$a2` (45 -> 35).
3. `if (p) {}` both before and after the copy, so `p` (in `$a1`) is live through the copy block and the copy address
   skips `$a1` to `$a3` (35 -> 0). Final loop body:

   ```c
   r = obj->count;
   if (p) {}
   obj->trail[i] = obj->trail[i - 1];
   if (p) {}
   if (r) {}
   p = &obj->trail[i];
   vec_add(&obj->trail[i], (Vec3 *)&obj->origin);
   ```

Failed experiments that would otherwise be repeated:

- The `r` blocker defined before the loop (any value, `r = p`, `r = arg0`, a pointer or `s16`): 45 at best; defined
  inside the loop but after the copy: 135-180. It has to first-appear in the loop before the multiply.
- `if (p) {}` only before or only after the copy: 35-180; `if (p) {}` before the call as well: 40.
- Helper variants: returning `dst` (185, `i` in `$v1`), a second caller (not inlined, 6770), not `static` (4795),
  one helper doing copy and add (760), separate copy helper (730+), a `step(obj, i)` helper (185/365).
- Loop-invariant empty-if tests (`arg0`, `arg0->field`, `&arg0->field`) at the loop top: 45-635.

What is controlled evidence and what is one function:

Each step's register move was checked in the raw allocation listing (colour order and the forbidden sets change
exactly with the added use). The match is one function, and the extra parameter and empty ifs are scaffolding: the
real source is probably cfront output with temporaries we can't reproduce (the C++ front end could not run). A
target register one slot later than the draft's in a leaf IDO loop is the sign to add a value that first-appears
earlier and is live in that block.
