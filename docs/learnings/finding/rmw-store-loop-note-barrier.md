---
title: A pointer update's store after an empty loop keeps later constant loads out of its load-delay slot
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-06
families: rmw_store_barrier
---

What the function (or case) looked like and the exact compiler and flags:

A 268-instruction N64 sprite-group spawner, KMC GCC 2.7.2 `-O2 -g` (as its eight neighbours). After a switch, the
arms join at `*p += 1;` (`lw $v0,0($v1); addiu; sw`), then two `applyToObjectsById(id, &callback)` calls. The target
keeps `lui/addiu $s0, callback` after the first call's `lhu $a0`; every candidate put it in the `lw`'s load-delay slot
(4 reordered rows, 120).

Why (sched.c, read from the `-dS`/`-dR` traces `passes.py` saves): both calls are one basic block. The second
scheduler's priority is the longest latency path from the block's start: the `lhu` depends on the store (may alias),
so it has priority 3; the `la` has no predecessor, priority 1, so in the backward list it is the only ready insn when
the `lw -> addiu` stall comes and fills it. `sched_analyze` makes the first insn after a `NOTE_INSN_LOOP_BEG/END` a
barrier: it depends on everything before and every later register set depends on it. With the store as that insn, the
`la` (and `lhu`) both get priority 3, and the tie goes by the first scheduler's order, which already had `lhu` first.

The source change, and the measured result before and after (scores, the judge used):

`*p += 1;` -> `{ s32 v; v = *p + 1; do { } while (0); *p = v; }` (also exact: `do { v = *p + 1; } while (0); *p = v;`
and `v = *p; do { v += 1; } while (0); *p = v;`). 120 -> 0 under `-O2 -g` (fast_judge, then the app's
`compiler_experiments` trial, applied with `suggest`); under the function's previous `-O2` profile 1550 -> 1430.
decomp-repair `rmw_store_barrier` writes the first form for `*p op= e`, `p[i] op= e`, `(*p)++`.

Failed experiments that would otherwise be repeated:

`do { *p += 1; } while (0);` (the `la` becomes the barrier insn and the `lhu` gets an anti dependence on it: 270);
a fence around the calls (605, 830); the `lhu` value staged in a local inside the fence (combine moves the load
past the loop note to the `$a0` set: 270); `(u16)D` instead of the halfword alias, prototypes with `u16` / function
pointer parameters, `rec`/`i` initialisers moved around the calls, `-mcpu` variants (all 120 or worse).

What is controlled evidence and what is one function:

One function; the mechanism is read from the scheduler's ready-list trace (priorities 1 vs 3) and the barrier code in
sched.c, and the three exact spellings agree with it.
