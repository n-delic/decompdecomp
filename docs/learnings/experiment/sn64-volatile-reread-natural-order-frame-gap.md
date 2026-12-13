---
title: SN64: volatile field re-reads become natural store order; a two-slot frame gap stays open
kind: experiment
compiler: SN64 GCC 2.7.2 -G0 -mips3 -O2
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A 1,012-instruction N64 actor update from a 3D platformer: a script interpreter switch, a steering block, a
position/velocity update and an animation byte-stream walk. It is built with `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb
-mhard-float`. The best source scores 22. Every instruction and register matches, and only the frame differs:
`addiu $sp,-0xA8` against the target's `-0xB8`. The target has 8 unused 8-byte slots between its 5 real spill slots
and the saved registers. This source has 6. Reload gives an unused slot to each pseudo that keeps `REG_N_REFS > 0` but
never gets a hard register. In this source the 6 pseudos are:
- the sign-extend temp of an `if (s16 field > 0) field--`;
- a sine-table address sum whose `(use)` combine left at a case label (`distribute_notes`, combine.c REG_DEAD);
- the 0x5E sign-extend in one case;
- three table-pair address sums.

The source change, and the measured result before and after (scores, the judge used):

22 -> 22, same frame. The velocity/position block used three `*(volatile s32 *)` re-reads (velocity X and Z just
stored, and position X just updated), each inside its own scope, plus m2c's `if (x < 0) x += 0xFFF; x >> 12` blocks.
The plain statement order needs none of them:
```c
o->vx = (s32)((u32)a * c + (u32)b * s) / 4096;
o->vz = (s32)(-(a * s) + b * c) / 4096;
o->x += o->vx;
o->z += o->vz;
dx = (o->x - o->ax) >> 5;
dz = (o->z - o->az) >> 5;
```
Each store through the object makes cse drop its memory equivalences (cse.c: a store to a non-scalar address
invalidates every `in_struct` entry), so the re-reads come back by themselves. Signed `/ 4096` expands to the same
branch form as m2c's bias block. The `(s32)((u32)...)` casts on the velocity X sum matter: plain `int` swaps the two
`mult` operands (37). A fourth volatile (a yaw field read inside the steering block) can also be written plain, at
the same score.

Failed experiments that would otherwise be repeated:

Frame (each measured by reading the compiled prologue, all with the code unchanged unless a score is given):
- 3,764 library children of the best (`prove_chain --families all --max-judged 0`): none below 22.
- 85 single-site narrow retypes, sine-cast spellings and `++`/`+= 1` swaps: all 0xA8.
- 277 statements each wrapped in `do { } while (0)`: no frame change (scores 22 to 142).
- 510 assignments each given an `s32`/`u32` temporary: no frame change.
- A function-wide `s16 *` sine-table pointer: no frame change when only some sites use it. Used at every site it
  scores 1947.
- The s16 decrement, a field `+= x * 8` and the countdown written six ways: no frame change.
- `o->f5E = old + 1` instead of `o->f5E++` removes one slot (0xA0). The `++` form is the one that adds it.
- The byte-stream walk (`c = p[1]; if (c != -1) { x = c; if (x < 0) o->f7A = 0x100 - (u8)c; ... }`) adds one slot
  (0xB0) when the zero-extend reads the `s8` variable and not its `int` copy, and when the new cursor is a fresh
  `u8 *` local. The `s8` pseudo then stays live, its sign-extend temp's `(use)` survives, and global-alloc's priority
  gives the `s8` pseudo `$v1` before the extended value: 42 (an `$a0`/`$v1` swap). The target tests the `int` copy
  (`bgez $a0`), so this cannot be the target's shape. About 600 spellings of that walk (copy type, test cast, cursor
  local, which variable the mask reads) gave 42, 0xA8 at 22, or worse.

The last volatile, a re-read of the position Y field in the then-arm of `if (flags & 4)` after the same field was
loaded into `$s1` before the test, still has no natural shape. Plain read: 502. `do { } while (0)` around the first
load: 562. The load written in both arms of the preceding `if`: 422, with no cross-jump.

What is controlled evidence and what is one function:

One function, not matched. The cse invalidation rule and the reload "unused slot = referenced but unallocated pseudo"
rule are read from the 2.7.2 source and confirmed in the `-dg`/`-dl` dumps of this function. That every one of
these frame edits leaves the code byte-identical was measured.
