---
title: A texture block decoder 22010 -> 0: block-local macro copies, -1 - y and a reused code variable
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

An N64 texture block decoder (343 instructions, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, the project's usual
profile): a 6-bit codec index picks a 0x68-byte codec record after a 4-byte header, then a `do { } while (count > 0)`
loop reads a 4-bit code from a 32-bit MSB-first word reader; codes 13..15 read a run length and store zeros into two
rows of the output (`*dst` and `*(u32 *)((u8 *)dst + stride)`), codes 0..12 read a literal index and decode a 2x4
block of `bpp`-bit pixels from a byte reader into two words. Both readers are statement macros expanded inline (one
`WGET` per field, eight `BGET`s per block). The saved best was m2c's draft at 22010, frame 0x90 against the target's
0x48.

The source change, and the measured result before and after (scores, the judge used):

All scores from `fast_judge.py` (the app's judge), confirmed with `compile_and_diff`.
- Hand rewrite from the assembly with the two macros, a codec struct, `dst = 0;` before the refill `if` (the target's
  delay slot), the byte reader's `bcur = (u8)(bcur << bn)` as a `u32`: 16925 -> 7595.
- One variable for the code and the decoded value (the target keeps both in `$a1`), with `idx = code - 13;` /
  `idx = code;` copies for the table reads: 7595 -> 4965. Statement orders by `grid.py`: 4420.
- `{ s32 bn = bpp; ... }` inside the byte-reader macro (a block-local copy per expansion) instead of one
  function-scope `bn`: 4420 -> 2868. With one `bn`, CSE (`make_regs_eqv`) keeps the longer-lived `bn` as the canonical
  copy of `bpp`, so `8 - bpp` is spelled `8 - bn` and never hoisted; per-expansion copies leave `bpp` canonical, loop.c
  hoists `8 - bpp` into `$a0`, the comparisons read `bpp` (`slt v0,t0,t4`), and only the last expansion (whose copy
  outlives `bpp`) uses its own register, exactly as the target does. decomp-repair `macro_copy_block_local`.
- `count += -1 - code;` for the run's count (the target: `addiu t,count,-1; subu count,t,code`); `(count - 1) - code`,
  `count -= code + 1` and `count--; count -= code;` all fold to `count - (code + 1)`: 2123 -> 1968.
  decomp-repair `decrement_sum_fold`.
- The second row's zero store written as `*(u32 *)((u8 *)dst + stride) = 0;` rather than a second pointer: loop.c
  strength-reduces it into its own register initialised after the loop's entry test, as in the target; `dst++` before
  `col++`: 1360 -> 940.
- The word reader's `n` block-local too: 940 -> 875; `width` inlined as `dims & 0xFFFF` (prove_chain
  `reload_temp_inline`, `store_run_move`): 390; codec pointer statement order (grid, 5040 orders): 370;
  `blockBytes = (rows * (bpp << 2)) / 8` (other spellings fold to `(rows * 4) * bpp`): 360.
- Last 72 register rows: the byte cursor `bcur` (`$v1` in the target) lost `$v1` to the last expansion's copy
  (priority 4.0 against 3.47). `bcur <<= bn; bcur &= 0xFF;` gives `bcur` 106 refs instead of 78 (4.71), but then the
  pixel value and the copies swapped `$a1`/`$a2`; reusing the dead `code` as the pixel variable (`BGET(code); word =
  code << 24;`) raised it above the copies: 360 -> 0. Neither edit alone moved the score.

Failed experiments that would otherwise be repeated:

- A function-scope `n` with the word reader's refill spelled `32 - (N)`: no change; the block-local `n` is what helped.
- A temporary for `bpp * 4`, a `(u16)` cast on it: the multiply order or extra masks, worse.
- `u8 bcur` gives `srav` for `bcur >> (8 - bn)` (the target has `srlv`).
- Codec table pointers read through `codec->litBits[idx]` instead of locals: 4888 (the hoisted addresses spill
  differently).

What is controlled evidence and what is one function:

One function, matched. The CSE canonical-register effect of block-local macro copies follows from `make_regs_eqv`
(it prefers the register whose life extends furthest) and should hold for any repeated macro that copies a
loop-invariant into a temporary; the `-1 - y` spelling is the only one of five tried that kept the decrement first.
