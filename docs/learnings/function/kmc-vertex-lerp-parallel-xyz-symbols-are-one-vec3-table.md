---
title: A vertex lerp over three parallel x/y/z symbols is one Vec3 table read [frame][index] in for/for (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 156-instruction N64 animation step (gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2, the function's own profile). It
interpolates 25 x 3 vertices between two key frames into a stack buffer and passes the buffer to a copy routine. The
target reads three symbols 4 bytes apart (`lui $at, %hi(D_..C0); addu $at, $at, $v0; lwc1 ...`, then `..C4`, `..C8`)
at `index * 0xC + frame * 0x150`, with `beq $a1, $t5(9)` choosing whether the next frame's `(frame + 1) * 0x150`
is added. It reloads the index (`lw $v1, 0($a0)`) after every `swc1`. m2c drafted it as two goto/do loops with
byte-offset counters (`var_t0 += 0xC`, `var_t6 += 0x24`), a stepped row pointer (`var_t3 += 0xC`,
`((2 - j) * 4) + var_t3`), a `u8 sp10[0x388]` output and `M2C_FIELD(.., f32 *, 0/4/8)` stores.

The source change, and the measured result before and after (scores, the judge used):

App judge (`fast_judge.py`, then `compile_and_diff`: 0, recorded matched). From m2c's clean rewrite (1401):
- the time global read as the `volatile f32` the project header declares (each read reloads): 821;
- the three stray arguments m2c passed the one-argument copy routine dropped: alone 1621, with the volatile 1041;
- the typed rewrite, all at once, exact (0):
  `typedef struct { f32 x, y, z; } VtxPos; extern VtxPos T[][28];` (0x150 / 0xC = 28), `extern s32 R[25][3];`,
  `VtxPos buf[25][3];`, and
  `for (i..25) for (j..3) buf[i][j].x = T[frame][R[i][2 - j]].x + (T[(frame != 9) ? frame + 1 : 0][R[i][2 - j]].x
  - T[frame][R[i][2 - j]].x) * frac + Off.x;` (likewise `.y`, `.z`), the index written inline at every use.

Undoing one part of the exact source at a time: the parallel symbols with byte offsets 3997, the output through
offset counters 1401, the index rows through a stepped `s32 *` 395, the volatile 580, the stray arguments 260. So all
three typed parts belong in one child. loop.c's reduction then gives back the target's offset givs, the inner-loop
invariants left in the outer body (`lui $t4, %hi(Off)`, `li $t5, 9`, both frame offsets), and `frame * 20` hoisted
into `$s0`.

Failed experiments that would otherwise be repeated:

prove_chain from the clean rewrite with every family: 1401 -> 986 at the default 400-variant cap, 695 at 4000
(dead_backedge_label, scalar_global_record_read, hoist_loop_base_ptr_offset, reload_temp_inline,
pointer_site_local_split, allocation_initialization_order). decomp-repair main's `propose` (every module, and every
rule passed by `--only rule:<id>`) has nothing below 695. The 695 state is unfaithful anyway:
hoist_loop_base_ptr_offset lifted `(s8 *)temp_a2 + 0` out of a loop that reassigns `temp_a2` (repair list 105e).
None of the existing record/stride modules (record_field_array, field_cursors_record_array,
nested_strided_record_for_loop, stepped_cursor_index, strided_table_loop, table_record_subscripts, and 20 more)
fires on m2c's shape (repair list 90a6).

What is controlled evidence and what is one function:

One function, judged exact in the app. The part-by-part scores are controlled (each from the exact source with
one part undone). Writing the typed source straight from the target's strides matched the first time: for a nested
m2c loop over byte offsets, try the typed rows before tuning the draft.
