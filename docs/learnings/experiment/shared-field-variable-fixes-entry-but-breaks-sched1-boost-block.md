---
title: shared field variable fixes entry but breaks sched1 boost block
kind: experiment
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function looked like: a 587-instruction N64 pickup-scan loop (SN64 GCC 2.7.2 build 0001, the flags above). It
loads a list header and a player pointer at entry. One loop walks 16-byte records through two pointer givs (`obj` for x,
`&obj->y` for y and z). Several arms call one spawn function with `(x << 5, y << 5, z << 5, ...)`, and two arms add bytes
from a random-number table. The saved best was 40. Every remaining row was in the entry: the list header and the player
pointer had swapped registers (ours `$a1`/`$a2`, target `$t1`/`$a1`).

Why the entry is wrong (read in `global.c`, confirmed in the `.greg` preference lines):
- The y giv's init `(set giv (plus list 8))` carries the list's REG_DEAD. `expand_preferences` merges preferences across
  any insn whose global dest has a REG_DEAD global, so the list inherits the giv's preferences.
- `set_preference` strips one rtx level, so `(set local (mem (reg giv)))` gives the giv the local's hard register. Each arm
  that reads `obj->y` into a LOCAL that local-alloc put in `$a1` adds `$a1`. The list (`5 9` in `.greg`) then takes
  `$a1`, the lowest preferred free register.
- Giving the player the higher priority (setting it twice: 0.088 to 0.294) does not help. In `find_reg` pass 0 it skips
  `$a1` because the lower-priority list prefers it (`regs_someone_prefers`), so it takes `$a2`.

The source change and the measured result (fast_judge = the app's judge):
- One function-scope `y` (and `x`) variable for the `obj->y`/`obj->x` reads in the three `$a1` arms. The reads become one
  multi-block pseudo, global-allocated, and add no preference. The entry then matches exactly, and the two plain arms
  match too.
- Keeping a local `y` in any one of the three arms keeps the entry wrong (40, 50).
- In the random-number arm, the shared variable breaks local allocation. In the matching source, the local `y` load is
  born early and holds `$a1` across the first random byte's lifetime, so that byte gets `$t0`. With `y` global, the
  arm's local y chain is born at the shift.
- sched1's `adjust_priority` boosts every insn whose dest is set once (`birthing_insn_p`, priority `7f000001`). The shift
  is therefore placed right before the y add, after the `$a0` argument set. The first random byte then takes the free
  `$a1`. Best with the global variable: 65.
- Making the y argument multi-set (`yArg = y << 5; yArg += r; yArg -= 0x800`) moves the shift early, and `x`/`y` take
  `$a0`/`$a1` correctly. But the y add also loses its boost and ties the `$a0` set at priority 5. luid picks the `$a0`
  set first in the backward scheduler, so the second random byte dies earlier, wins local-alloc's normal pass
  (`QTY_CMP_PRI`) and takes `$t0`. The two random bytes are swapped: 255.
- So the target needs a y-shift destination that is set more than once while the y add's destination is set once. A
  copy-then-shift (`t = y; t <<= 5`) and dead first stores are folded by cse and deleted by flow before the count is
  taken. Combine keeps the count only when the second set is in place (`i2dest_in_i2src`).

Failed experiments that would otherwise be repeated (about 6000 candidates, one judge process at a time):
- Statement orders of the random-number arm: random topological orders over the loads, the three pointer stores, the
  byte reads and the argument statements, about 3000 samples.
- Staged or in-place forms of every chain:
  - x, y and z: in-place shifts, two- and three-statement arguments, sub-before-add;
  - the random bytes: `u8` or `s32`, in place or not;
  - the reads: `*p++` forms, `random[i]` forms, and a struct-typed pointer that makes the byte read in-struct.
- Arguments written inline in the call.
- Reusing other temporaries (`zArg`, a spare `ys`) for the y shift, so that its destination is set more than once.
- Sharing the random-byte variables with the other random-number arm, which makes them global.
- Flags: `-fno-schedule-insns` (9005: sched1 is part of the target). `-fno-expensive-optimizations`, `-fforce-addr` and
  `-fno-delayed-branch` all scored worse. `-fno-caller-saves`, `-fno-cse-skip-blocks`, `-fno-thread-jumps`,
  `-fno-force-mem`, `-fno-defer-pop`, `-fno-peephole` and `-fno-function-cse` were neutral. `-O1` and `-O3` were
  neutral or worse.

What is controlled evidence and what is one function: the global.c and sched.c rules above are read from the build's
source folder (`toolchains.source_for`) and checked against `.greg` preferences, `.lreg` allocations and
`--sched-verbose` ready lists. Everything else is one function, and it is still unmatched. Next step for whoever takes
it: find a source in which something other than a local `y` load holds `$a1` across the first random byte.
