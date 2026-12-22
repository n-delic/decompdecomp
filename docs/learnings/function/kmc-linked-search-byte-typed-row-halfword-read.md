---
title: a linked-list walk over halfword rows: one loop variable, not m2c's temp, and the table typed s16 [][28] (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 29-instruction N64 leaf (a racing game) that follows a chain of links through a
table of 0x38-byte records, the link at a halfword column picked by its second argument, until the link is negative
or comes back to the start, and returns the last index before that. The target has an 8-byte frame with nothing
stored in it, `sll 16; sra 15` for the column, `lh` for the link and a branch-free `nor; srl 31` / `xor; sltu` / `and`
for the loop test.

The source change, and the measured result (the app's judge, `fast_judge.py`, confirmed with `compile_and_diff`):

```c
extern s16 D_8015B490[][28];

s16 func_800CB3F8(s16 arg0, s16 arg1) {
    s16 prev;
    s16 idx;

    idx = arg0;
    do {
        prev = idx;
        idx = D_8015B490[idx][arg1];
    } while (idx >= 0 && idx != arg0);
    return prev;
}
```

From the saved best (705: a temp `h` loaded first, `prev = idx; idx = h;`, the test on `h`, and the read written
`*(s16 *)((u8 *)D + (s16)arg1 * 2 + idx * 56)`):
- one loop variable, `prev = idx; idx = <read>;` with the test on `idx`: 705 -> 10 (the `addu` operands of the
  row sum stay the wrong way round);
- the read as the typed row subscript `D[idx][arg1]` with `extern s16 D[][28]`: 10 -> 0; alone it is 695;
- `s16 arg1` in place of `s32 arg1` with a `(s16)` cast changes nothing.
The empty 8-byte frame comes by itself: no scaffolding (`u8 __repair_frame[8]` in the permuter's seeds is not needed).

The library (v0.6.716) finds it from the saved best by itself: `temporary_hoist` 705 -> 10, `linear_subscript_view` 10 -> 0.
From m2c's draft it did not: m2c typed the table `extern u8 D[];` and wrote the read
`*(((s32) (arg1 << 0x10) >> 0xF) + ((v * 0x38) + D))`, a byte read where the target loads a halfword, and wrote the test
`((u32) ~h >> 0x1F) & (h != arg0)`. Every Deep Permuter state kept the byte read and stopped at 760 behind frame
scaffolding. With decomp-repair main: `nonneg_shift_test_inline` 1540 -> 1180, `unknown_symbol_indexed_width`'s
eighth site (decomp-repair #4210) -> 705, `temporary_hoist` -> 10, `symbol_address_local` -> 0.

Failed experiments that would otherwise be repeated: `s32` locals (1915); `s16 idx, prev` with an `s32` temp (1090);
the halfword cast `*(s16 *)` alone on the draft (1715: worse until the test is `>= 0`, then 825); the typed subscript
alone on the draft (1590).

What is controlled evidence and what is one function: one function; each score above is the app's judge on that
function. The sister search in the same file (the seventh site of `unknown_symbol_indexed_width`) has the same row read.
