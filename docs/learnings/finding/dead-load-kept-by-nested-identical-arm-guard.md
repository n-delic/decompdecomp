---
title: A dead halfword load kept by a nested identical-arm guard, and the chain of local-web steps before it
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

What the function (or case) looked like and the exact compiler and flags:
A 774-instruction N64 camera update (SN64 GCC 2.7.2, `-G0 -mips3 -O2`), saved best 2015. The target has a dead
`lui/lhu` of a flag halfword right after a stack store (`sh $v0, 0x5c($sp)`) and before the loads of a block of
camera updates; the source had an empty `if (FLAGS & 0x100) { }` there.

The source change, and the measured result before and after (scores, the judge used):
All scores are fast_judge with the function's own profile; each step was recorded in the app.

| step from the previous row | score |
| --- | --- |
| saved best | 2015 |
| a scalar global read as a one-member record (`member_alias_pair`) | 1605 |
| look-direction chain on fewer locals: `dz = s1 - z; lz = dz >> 5` folded and written back into `s1`, `s0`'s value computed in `lx` itself (`chain_local_absorb`) | 1540 |
| the constant-offset term of a sum (`d * 4 - 0x3E10`) staged in a local, the next statement slid past one lookup (`offset_term_slide`) | 970 |
| `cam->flags \|= 0x1000` as `f = cam->flags` (hoisted above two constant stores), `f \|= 0x1000`, `*(u16 *) ((u8 *) cam + 0x22) = f` (`member_rmw_steps`) | 240 |
| `v = A; ...; if (w) v = B;` as `if (w) v = B; else v = A;`, `w`'s value in a dead local, `v`'s value in its own local (`else_arm_web`) | 200 |
| the dead load kept by a nested identical-arm guard, with a member carried across its join (`dead_load_guard`) | 0 |

The guard: `if (F & 0x100) { if (F & 0x200) { R } else { R } } else { R }`, `R` the next two statements. jump2
cross-jumps the identical arms and deletes each branch with jump.c `delete_computation`, which walks back from the
compare deleting the setter of every register with a `REG_DEAD` note and stops at a jump or label. The inner compare
is the load's last use and the outer branch stops its walk; the outer compare is not the last use, so only the `and`s
go. One level (or `&&`, `||`, or a two-`and` compare in one test) deletes the load too.

`R` must stay small: every copy adds references before global.c ranks pseudos. Five statements of camera updates
raised the camera pointer's priority from below a local's (1.01) to 1.07 and swapped `$s1`/`$s2` (1425, 123 rows);
two statements did not. But the join then ends `R`'s block, so `cam->x` read in `R` was loaded again for its update
after the join (720). Reading it into a local in `R` and updating through the local (`pm = cam->x; ... pm += ...;
cam->x = pm;`) fixed that (40), and reading the other operand into a local first (`tq = t->x; pm = cam->x; s0 = tq -
pm;`) restored the load order (0).

Failed experiments that would otherwise be repeated:
Empty `if`, an `if` with a dead-local body, `volatile` reads or a block-scope `extern volatile` (every read volatile:
1910-2110), a volatile cast (an `la` + `lhu`, 535), one-level identical arms (920/1515), `&&`/`||` and
`(F & 0x100) == (F & 0x200)` conditions (load deleted, 1625), an inner condition reading a local to add references to
it (no change, 1425), and a split guard with only part of `R` nested (4525).

What is controlled evidence and what is one function:
One function. The `delete_computation` reading is from the compiler source and matches
`dead-float-extend-kept-by-nested-identical-arm-compares.md` (GCC 2.8.1). The guard is scaffolding, not the original
source. decomp-repair families `chain_local_absorb`, `offset_term_slide`, `member_rmw_steps`, `else_arm_web` and
`dead_load_guard` write the steps from 1605 to 0.
