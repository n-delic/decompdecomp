---
title: A row pointer computed before the branch, two arm stores in the target's order and a byte store at its own width (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 49-instruction N64 racer setter, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (the project's profile, unchanged). Two
halfword parameters (the target copies `$a1` and sign-extends it at entry, and tests `sll $a0, $a0, 16`), a state record
`gRacerStates + i * 0x8B4`, a record row `gRacerRecords + slot * 0x2C8` whose index is a halfword read from another
table, and an `if` whose `then` arm stores a byte of a 7-byte-stride table twice (`sh` to the state at 0x6BC, then the
same byte reloaded and `sb` to the row at 0x101). The saved m2c best scored 2210: the row address inline in the arm,
the 0x101 store first and as `s16`, the test through `temp = arg0 << 0x10`, and a four-argument call.

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py` (the app's judge), confirmed in the app (matched, 0):
- the row pointer computed before the `if` (the target builds it before the `bnez`, its last `addu` in the slot): 2210 -> 645
- the two arm stores in the target's order (0x6BC first): 645 -> 500
- the 0x101 store as `u8`, the target's `sb` (m2c's `s16` store of a `(u8)` value writes a byte the target never touches): 500 -> 305
- `if ((s16) arg0 == 0)` with m2c's `temp = arg0 << 0x10;` dropped (kept, the test alone changes nothing): 305 -> 210
- the call with the two arguments it takes (neutral here, 210), then `s16 arg1`: 210 -> 0

Each of these alone on the saved best is no better or worse (call arguments 2460, `s16` parameters 2835, store order 2835,
store width 2260); only the row pointer moves first. A typed rewrite (`char *` locals, `s16` parameters) reached 665 at
once, and the 7-byte table read as a record element (`typedef struct { u8 b[7]; } R7; D[i].b[0]`) made it 0; from that
665 the library's `temporary_hoist` also reaches 0. In the m2c spelling a word temporary (`temp = arg1 * 7; *(D + temp)`)
gives the same code as the record read.

Library: decomp-repair #4318 rules `arm_row_base_hoisted_block`, `neighbour_cast_stores_target_order`,
`cast_store_target_byte_width` (the first three steps); the shifted test is repair request 1797936799-a387 (needs a
"not read before reassigned" guard); `call_arity` and rule `m2c_arm_base_offset_row_read` exist.

Failed experiments that would otherwise be repeated:

- `*(u8 *)((char *) &D + i * 7)` and `*(D + i * 7)` for the table read: 665, as `D[i * 7]` (cse shares the base address).
- `if ((s16) arg0 == 0)` keeping `temp = arg0 << 0x10;`: no change.
- `arg0` as `s16` with `arg1` left `s32`: 210; `arg1` alone `s16`: 400. `arg0` may stay `s32` with the cast in the test.

What is controlled evidence and what is one function:

One function. The scores are the app's judge on that function; the rules' children were checked with the library's
built binary on the C before each step and on C without the shape (no child).
