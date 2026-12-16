---
title: IDO -O1 flood fill: byte register locals and a folded call sum shrink the frame
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-16
---

What the function (or case) looked like and the exact compiler and flags:

A 125-instruction N64 recursive flood fill (IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, the
project's profile, unchanged): it checks a cell against a 4x4 window, tests a byte grid and a 10-column map of 3-byte
cells, marks the grid and returns `1 +` the counts of four recursive calls. The saved best stood at 35 after more than
24 scored trials by several agents and a full prove_chain run (430 children, none better): every instruction right,
but the frame `addiu $sp, -0x60` against the target's `-0x48`, so 35 stack-offset rows. Its shape was m2c's:

```c
extern s32 D_800E1F30;
s32 func(s32 arg0, u8 arg1, u8 arg2, u8 arg3, u8 arg4) {
  register unsigned int temp_t4; register s32 temp_t9, temp_s2, temp_s3, temp_s4, temp_s5, temp_s6;  /* one per line */
  temp_s2 = arg3 + 3; temp_s2 &= 0xFF; ...                         /* four byte values, masked after each assignment */
  if (*((s8 *) ((arg0 + (temp_t4 * 4)) + temp_t9)) == 0 && *((u8 *) (D_800E1F30 + ((arg1 + (arg2 * 0xA)) * 3))) == 7) {
    *((u8 *) ((arg0 + (temp_t4 * 4)) + temp_t9)) = 1;
    temp_s6 = func(arg0, arg1, arg2 - 1, arg3, arg4) & 0xFF;  /* temp_s5, temp_s4 likewise */
    return ((func(arg0, arg1, arg2 + 1, arg3, arg4) + ((temp_s4 + temp_s5) + temp_s6)) + 1) & 0xFF;
  } ...
```

The source change, and the measured result before and after (scores, the judge used):

Four edits, scored with the app's judge-worker (`fast_judge.py`) and confirmed by `compile_and_diff` (0, matched):

| edit | from the saved best (35) | removed from the match (0) |
|---|---|---|
| A. the three call temporaries folded into the `return` sum, function returning `u8` | frame 0x58 | 35 (frame 0x50) |
| B. the four masked word `register` locals declared `register u8`, masks dropped | frame 0x50 | 35 (frame 0x58) |
| A + B | 60 (frame 0x48, 12 register rows) | |
| C. `s32 arg0` as `s8 (*arg0)[4]`, read `arg0[i][j]` | 35 | 50 |
| D. `extern s32 D` as a pointer to 3-byte records, read `D[x + y * 10].f0` | 35 | 25 |
| A + B + C + D | 0 | |

- The frame follows the declared locals' widths: one unused `register s32` local added 8 bytes to the matched frame, an
  unused `register u8` added none. So IDO -O1 appears to give each declared local a home, `register` or not
  (hypothesis; the same reading as `register_temp_return_sink`'s), and m2c's word temporaries for byte values and for
  call results are what made the frame 0x18 too large. IDO keeps the call results of a sum in `$s4..$s6` itself.
- The order of the calls in the folded sum is bytes: `f1 + f2 + f3 + f4 + 1` (the assignment order) and the in-place
  `(f4 + ((f3 + f2) + f1)) + 1` scored 50 and 30; `f3 + f2 + f1 + f4 + 1` (the temporaries in the order the old sum
  named them, then the remaining call) gave the target's call order.
- C and D are operand-order fixes: IDO adds an `s32` base and its scaled index in the other order from a pointer's
  `p[i]`; `*(D + i * 3)` and `(i * 3)[D]` on a `u8 *` stayed at 25, only the record type fixed it.
- The `& 0xFFFFFFFF` m2c left in the record index did not matter.

decomp-repair families: `ido_register_byte_narrow` (B), `ido_register_call_sum_fold` (A, three orders),
`ido_register_byte_frame` (A + B), `ido_register_byte_frame_retyped` (A + B + C + D as one child: the only path a search
that takes improving steps can follow, since A + B alone is worse), `int_param_row_array` (C) and
`word_global_record_pointer` (D).

Failed experiments that would otherwise be repeated:

- Earlier agents: removing `register` from subsets of the seven locals (frame 0x50-0x58, scores 93-4545), all seven
  plain (4545, frame 0x40, everything on the stack at -O1), `u8` for all seven including the call temporaries (3255),
  `u8` return type alone (240), declaration order (160).
- The call temporaries as `register u8` with a `u8` return: frame right but 1035.
- `u8 (*arg0)[4]` instead of `s8`: 225 (the read is signed).

What is controlled evidence and what is one function:

One function, verified by the app's judge. The frame-per-declared-local reading is an observation on this function
(an unused local of each width), not a reading of IDO's source, which is not available.
