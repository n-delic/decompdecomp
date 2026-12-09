---
title: rotating strip builder: literal floats, copied loop tests and the movables that need them
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 -mno-check-zero-division
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

A 655-instruction N64 effect builder in an overlay linked without its KSEG0 bit (SN64 GCC 2.8.1, the flags above; the
per-function `-mno-check-zero-division` was added by this match). It fills a 0x90-byte parameter record on the stack,
converts two products to bytes through `(u32)` casts, then runs four passes (`for (i = 0; i < n; i++)`, `count = 360 /
n`): each pass allocates a vertex buffer, rotates a point with a 3x3 matrix twice (a global rotation, then the record's
matrix), and fills two strips of four `Vtx`-like records per row (positions in one loop, texture coordinates and
colours in a second), then hands the buffer to a draw call. Fifteen literal-pool words in the target (`lui $at, 0x21;
lwc1 ..`): 180, 32, 255, 2^31, 255, 2^31, 255, 2^31, 1, 3, 1, 4, 100, 1, 2^31 in code order. The saved best (16986)
spelled them as `*(f32 *)0x216A28` reads, the 2^31 conversions by hand, and kept every vector in one frame struct.

The source change, and the measured result before and after (scores, the judge used):

A clean rewrite from the target, with literals (`255.0f`, `(u32)` casts: GAS's `li.s` gives one pool word per use in
code order, so the pool's order is the code's), then one edit at a time. Scores are the local fast judge with the
function's flags plus `-mno-check-zero-division` (literal source only links once the code is exact, so the steps were
also measured by an instruction-text comparison that wildcards the pool address: differing rows in brackets).

| step | edit | score (rows) |
|---|---|---|
| 0 | clean rewrite, literals, plain `for` loops, `vp[k]` with `vp += 4` | 19314 (290) |
| 1 | `a = arg0->x; b = arg0->y;` loaded in each arm before the `!= 0.0f` test (cross-jumping shares the `b - 1.0f` tail) | 18044 (272) |
| 2 | `n = 4;` set before the earlier `if`/`else`, not after it: cse knows constants only inside an extended basic block, so the div keeps `li $t2, 4` and the copied loop test stays `beqz $t2` | 15579 (241) |
| 3 | vertices indexed by the counters (`verts[j * 4 + k]`, `verts[nverts + k]`) instead of a walked `vp` (loop.c then reduces them to a pointer without bias) | 9349 (141) |
| 4 | `b` declared before `a` (local-alloc order) | 9304 (132) |
| 5 | per vertex `tc[1]` stored before `cn` | 7619 (88) |
| 6 | the rotation `H = rot * G` as an inline helper taking the matrix pointer: each inlined site gets its own pointer pseudo, so the inner loop keeps a second `&D_8002D3C0` (`$s2` beside `$fp`/`$s4`) and the byte alpha spills to the stack as in the target | 6172 (51) |
| 7 | `uvStep = 1.0f / d;` above the `(u32)` conversion: the conversion's join starts a new cse block, so the second loop's copied test loads 1.0 again and its `float (j)` pseudo lives one insn longer; with the first loop's guard that is enough for loop.c to hoist the `0.0` (REG_EQUAL of `(float) 0`) into `$f29` | 4845 (10) |
| 8 | `tmp = (u32)(alpha / d); colorStep = tmp;` (the target copies the conversion's result, `move $t1, $v1`) | 4520 (2) |
| 9 | `nverts += 4` in the `for` header after `j++` (the target steps `j` first) | 0 |

The app's `compiler_experiments` trial with `-mno-check-zero-division` added was EXACT, and `suggest` with that
compiler, flags and source saved the match (judged 0 by the running app).

Which steps decomp-repair reproduces exactly: step 9 (`loop_tail_step_into_for`), step 2 (`constant_above_branch`,
added for this match), steps 4 and 7 (`priority_tie_declaration_order`, `statement_slide` and others). Steps 1, 3, 5, 6
and 8 have no family yet.

Failed experiments that would otherwise be repeated:

- An explicit guard `if (0.0f < d - 1.0f) do { } while (j < d - 1.0f)`: cse then shares one `d - 1` for guard and end
  test (the target's end test has its own `1.0` word, `d - C5C`, hoisted to the inner preheader). The `for` loop's copied
  test is right; SN 2.8.1 cse leaves `(float) j` with a REG_EQUAL 0.0 note instead of folding it (a `short` counter
  folds, but then every step sign-extends).
- Computing the allocation size before the outer loop: hoists the 0.0 but moves the `trunc`/spill out of the preheader.
- `do { } while (0)` around the vector subtraction: hoists the 0.0 but stops loop.c matching the guard's `d - 1` with the
  size's.
- A shared `rm = D_8002D3C0` pointer for both rotation sites (280 rows): the sites need separate pseudos.

What is controlled evidence and what is one function:

One function; every step judged as above, the last confirmed byte-identical by the app. The loop.c mechanism (a movable
whose source is a REG_EQUAL constant is moved as a constant only when `threshold * savings * lifetime >= insn_count`,
with matched movables' lifetimes and savings added) is read from gcc-2.8.1's
loop.c and the `-dL` dumps of steps 6 and 7 (`Insn 1407 ... life 3, move-insn savings 2 not desirable` before step 7).
