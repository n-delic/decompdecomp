---
title: float record assignment as member copies
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 281-instruction N64 camera-collision function (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): it builds an
eye and a look-at point (`Vec3`, `typedef struct { f32 x, y, z; }`), copies them into a two-point segment, walks the
level's sectors with a mesh query, and stores the two points back into the camera record. The target copies every
`Vec3` with `lwc1`/`swc1`, interleaved with the float arithmetic around it.

The source change, and the measured result before and after (scores, the judge used):

- `seg[0] = eye; seg[1] = at;` (a record assignment: GCC copies it with `lw`/`sw`) written member by member
  (`seg[0].x = eye.x; ...`): 2891 -> 0 from the matched source with only that change undone (fast_judge, the app's
  profile).
- `cam->at = at; cam->eye = eye;` written member by member: 4425 -> 0 the same way.
- Not every record copy is member copies: the copy of the query's hit point (`best = query.pos;`) stays a record
  assignment; the target loads all three words with `lw` and the dead middle store is removed.
- Other steps of the match, all already in the library: an explicit `case 0:` beside `default:` gave the switch tree's
  `slti` range test (`default_neighbour_case`, 320 -> 0 at the end), `a < b` as `b > a` for the load order
  (`comparison_sides`), and a late parameter copy that swapped two callee-saved registers whose allocation priorities
  differed by 0.0006 (`entry_parameter_copy`, 120 -> 0).

Failed experiments that would otherwise be repeated:

- The `$s7`/`$fp` swap (priorities 0.325 vs 0.324) did not move with switch spellings, loop shapes (`do`/`while`,
  index vs pointer walk), declaration order or float temporaries; `entry_parameter_copy` (`player = player_in;`
  after the declarations) fixed it.
- One shared store after the switch (`cam->speed = speed;`) cut the camera pointer's references so far that it was
  spilled instead (120 -> 1955).

What is controlled evidence and what is one function:

One function, two independent record copies, each measured alone. The repair family is
`float_struct_assign_fields` in decomp-repair.
