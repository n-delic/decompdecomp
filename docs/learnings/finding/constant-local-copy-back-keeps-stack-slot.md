---
title: A constant byte local copied back after its in-loop copy keeps its stack slot
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 -mno-check-zero-division
evidence: observation
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

A 570-instruction N64 ribbon effect (SN64 GCC 2.8.1, flags above) with three `u8` colour locals set once to literals
(`0xA0`, `0x13`, `0xFF`) before two nested loops, passed to four vertex calls per segment: the first two get them
(or zero on the first segment), the last two through copies made in the segment loop. The target stores the three
bytes once (`sb` to 0x13C-0x13E) and reads them with `lbu` from those slots inside the loop; the copies live in
`$s4`-`$s6` and leave dead `move $tN, $sM` behind. The draft had no slots at all: each local was set once to a
constant, so local-alloc's `update_equiv_regs` gave it REG_EQUIV and reload wrote the literal at every use.

The source change, and the measured result before and after (scores, the judge used):

- Copy each local back right after the copies (`d0 = r; d1 = g; d2 = b; r = d0; g = d1; b = d2;`): the second set
  stops the REG_EQUIV, the locals are spilled to the target's slots, and the copies take the target's callee-saved
  registers. fast_judge 5325 -> 4240. Now offered by decomp-repair's `constant_copy_back` family (PR #2850).
- Then wrapping the body of the outer backward-`goto` loop in `do { ... } while (0);` (the `if (j < count) goto next;`
  after it): 4240 -> 3895. The extra loop notes raise the loop depth flow.c weights the inner body's references by,
  which fixed the local-alloc temporaries of the 3x3 matrix products (`$f4`-`$f7`), while loop.c still leaves
  `&D_8002D3C0` in the inner loop's preheader as the target has it. A real outer `do`/`for` loop fixes the
  temporaries too (4490) but hoists that address to the outer preheader.
- The app's score for the same source is higher (8925 -> 7495) because the function's saved profile lacks
  `-mno-check-zero-division`, which the target's bare `div`s need.

Failed experiments that would otherwise be repeated:

- Restating the literals at the end of the outer loop (loop_constant_restate): slots appear, 5710 (three extra `sb`).
- The copy back placed anywhere after the `if (i == 0) c = 0; else c = r;` select, or the copies themselves moved
  after it (the target's order: the select loads the slots, the copies load them again): cse treats `r = d0` as a
  no-op, deletes it, and the constants come back (9547-12263 with every placement tried).
- Copying back in the select's else arm (`r = c0;`): 4400; both copy-backs: 4540.
- `u8 col[3]` instead of three locals: slots at 0x138, 8354. Initialisers, `unsigned char`, `s32`: no slots.

What is controlled evidence and what is one function:

One function, read from its `.lreg` dump and the asm. The no-op copy back is not plausible original source; it is
scaffolding that reproduces what a second, real set of the locals did in the original (where that set was is
unknown). The match is not finished: the target's select loads the slots before the copies, which no shape tried
reproduces, and the global float registers (`angle`, `angle2`, `h`, `u`) are still permuted.
