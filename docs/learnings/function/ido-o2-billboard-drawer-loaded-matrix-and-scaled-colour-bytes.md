---
title: IDO -O2 billboard drawer, a frame copy of a matrix, u8 locals for float colours scaled by 255.0, and the cursor in its own parameter
kind: function
compiler: ido-5.3 -O2 -mips2 -32 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 413-instruction N64 function that walks a ring of particle records backwards. For each live one it interpolates a
scale, a hue/lightness colour and an alpha between two ends, copies a 4x4 float matrix into the frame, scales and places
it, converts it (`guMtxF2L`), converts the colour with a call, and appends seven display-list packets to the cursor it
takes and returns. The address range's profile was `-O2 -mips3`, where the saved best stood at 26838 after 123 attempts.
The target has `bnel`/`beql`, `ldc1`/`sdc1` and no 64-bit integer instruction: `-mips2`. Note after note asked the next
agent to write the "full matrix body" and size the frame first; typed records gave the frame by themselves.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, then the app: 0. A plain rewrite with typed records and one SDK-style block a packet was 7982 at its first
compile; what was left:

| form of the colour packet (`cfc1; ctc1; cvt.w.d; andi 0x78` four times) | score |
|---|---|
| each channel converted inside the packed word | 7982 |
| `u8 r, g, b;` set from `rgb.r * 255.0` before the first packet, the alpha `(u8) (a * 255.0)` in the word | 30, frame rows only |
| the same without the `(u8)` on the alpha | 285 |
| `u32` locals | 8056 |

The 30 were homes: at `-O2` every declared scalar has one. No pad was needed: a local each for the scale and the alpha
(they had shared one), and the three `u8` declared after the matrix.

From m2c's draft (34782 under this profile), what each other piece is worth:

- the matrix as one record assigned whole (`mf = cam->mtx;`): 6817 without it and 1608 with it,
  before the two last points below. m2c leaves
  `M2C_MEMCPY_ALIGNED(&spA8, arg2 + 0x4C, 0x40)` and twelve floats; the offset is in bytes though `arg2` is an `s32 *`;
- the call's output colour read as members of a record: 5003 with `f32 spE8[3]` and `spE8[0]`, 33 with `spE8.r`. The array
  exchanges two saved registers through the whole function and moves the cursor's steps, far from the reads;
- the constant written `255.0`: 5022 when it stays m2c's local loaded from the pool symbol before the loop;
- the list's cursor kept in the parameter (`gfx = f(gfx, ..);`), and the interpolation reading record members, not
  casts: the cursor alone 1033, the members alone 613, both 33.

decomp-repair #4559 has these as rules (`m2c_frame_matrix_loaded_copy`, `m2c_scaled_colour_channels_u8`,
`m2c_local_cursor_packet_run`, `m2c_call_result_cursor_two_arm_packet`, `m2c_row_element_temp_subscript`,
`out_colour_record_named_members`). With the library's `stack_run_array`, `m2c_field_record_view`, `source_variable_reuse`
and `ido_sp_declaration_order` they take the untouched draft to 0, in either order of the first two steps.

Failed experiments that would otherwise be repeated:

- `prove_chain --families all` from the draft, before those rules: 34782 -> 29648 -> 24708 and out of its 400 variants. Its
  second step (`narrow_call_term_local`, the alpha alone as a `u8`) hides the packed word from the colour rule.
- Respelling the packets (member stores, casts, the cursor's step as `+= 2`, the colour locals at function scope): seven
  sources, one listing.
- A three-float colour record: the reads are right, but the frame is short of its fourth word (9, frame rows only).

What is controlled evidence and what is one function:

One function. The array against the member read and the `u8` locals against the inline conversions are controlled here (one
edit each on otherwise identical source).
