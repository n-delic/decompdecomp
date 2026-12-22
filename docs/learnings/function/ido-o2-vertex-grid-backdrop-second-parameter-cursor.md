---
title: IDO -O2 textured vertex-grid drawer, its display-list cursor the second parameter, from its constructor's record and SDK macros
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 298-instruction N64 function that takes a record, a display-list cursor, an image and four `u8` channels, writes fourteen state
packets, calls two matrix routines, then loads a 64x30 texture tile and draws two triangles for each cell of the record's
vertex grid, and returns the cursor. The project's default is `-O1 -mips1`, where 100 attempts had left the best at 32734. The
target fills its delay slots and copies the cursor before each packet (`or $v1, $s0, $zero; addiu $s0, $s0, 0x8`): `-O2`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, then the app: 0 at the third compile. Written from two matched neighbours: the record from the function just before
it (its constructor), the packets from a look-alike that draws the same tiles without vertices.

| source | score |
|---|---|
| typed record, one packet macro a line, the tile load's seven on one line; the first call's zero as `0.0f`, `v` and `x` stepped at the body's end | 635 |
| the same under `-O2 -mips1` | 2265 |
| that zero as an `s32` argument | 225 |
| and `v`, `x` stepped in the inner `for` header after the counter (either order) | 200 |
| the parameter `f32`, its zero spelled `0` | 0 |

The zero: the call passes float zero twice, in `$a1` (`addiu $a1, $zero, 0`) and on the stack (`mtc1 $zero; swc1`).

| the two zeros, both parameters `f32` | score |
|---|---|
| `0.0f` and `0.0f`, or `0` and `0` | 610 |
| `0` and `0.0f`, `0.0f` and `0`, `0.0` and `0.0f`, `0.0f` and `0.0` | 0 |
| `-0.0f` and `0.0f` | 200 |

Spelled alike they are one constant in a float register (`mtc1 $zero, $f0; mfc1 $a1, $f0`); spelled differently each is built where
it goes. (Why is a hypothesis: the constants are compared by their text.) An `s32` parameter gives `move $a1, $zero`.

From m2c's draft (27262 under this profile), each step the child of the one before:

| decomp-repair rule | score |
|---|---|
| `m2c_vertex_tile_grid_loops` (#4582) | 14355 |
| `m2c_packet_run_second_param_cursor` (#4582) | 1793 |
| `gbi_packet_macro_words` (a bare second channel, #4582) | 635 |
| `m2c_masked_byte_parameters_u8` | 227 |
| `ido_prototype_float_zero_register_argument` | 27 |
| `base_offset_record_address` | 12 |
| `ido_sp_declaration_order` | 0 |

The last step works because the first rule names the outer counter and the row after the `spXX` slots they are saved in: m2c's
`sp60 = var_a2;` round the inner loop says where the variable is declared.

Failed experiments that would otherwise be repeated:

- The library as it was, from the draft: 19717, 18932, 17658 after 700 variants. `m2c_packet_run_param_cursor` steps `arg0`, here the
  record, and `m2c_local_cursor_packet_run` (21157) pairs words of different packets: both are wrong programs with better scores.
- The saved best (32734) no longer compiles: `cfe` refuses arithmetic on `void *`. A draft with `u8 *` pointers does.

What is controlled evidence and what is one function:

One function. The two zero spellings, the ISA and the `for` header steps were each changed alone.
