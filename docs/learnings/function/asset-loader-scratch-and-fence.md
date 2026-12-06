---
title: Asset loader: one-shot fence on a global add, arm scratch split, u16 half-swap temps
kind: function
compiler: SN64 GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game's named-texture loader (1006 instructions): looks the name up in a texture table, DMAs a pack header,
byte-swaps 32-bit fields (`(swap16(lo) << 16) + swap16(hi)` written out by hand), decompresses the image, fills a
24-byte table entry field by field after `strcpy`, then loads an optional mask. SN64 GCC 2.8.1, function profile
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

The source change, and the measured result before and after (scores, the judge used):

All scores are the app's exact judge (`fast_judge.py`, confirmed by `setup.py try`), from the saved best of 2835:

| step | change | score |
|---|---|---|
| 1 | `do { D_8006DFFC += sp1428; } while (0);` (a global read-modify-write after a call): the first scheduler no longer hoists the next `if`'s stack load above the store | 2835 -> 2545 |
| 2 | `++i; p += 0x18; } while (i < n);` as `p += 0x18; } while (++i < n);` | 2545 -> 2485 |
| 3 | the pointer local reused as the DMA size in an arm (and reset at its end) split: a `u32 size` for the arm, the pointer set once after the `if` | 2485 -> 2050 |
| 4 | the second `findAssetEntry` result stored in the earlier result's local (`void *`, last used above): one pseudo, the target's `$s6` | 2050 -> 1770 |
| 5 | each `x >>= 16; x = hi + (((x & 0xFF) << 8) + (x >> 8));` as `{ u16 lo = x >> 16; x = hi + (((lo & 0xFF) << 8) + (lo >> 8)); }` | 1770 -> 1685 |
| 6 | `t = (a + 0xF) >> 4; a = t * 0x10;` as `a = ((a + 0xF) >> 4) * 0x10;` | 1685 -> 1675 |

Steps 1-4 are the decomp-repair families `global_rmw_fence`, `do_while_pre_increment`, `arm_scratch_split` and
`dead_local_call_result` (module `arm_scratch_repairs`), each reproducing its step exactly from the source before it.

Step 5: an unsigned temporary (`u32 t = x >> 16`) is folded by combine into `(x >> 8) & 0xFF00`, one instruction
shorter, which shifts every later branch (+535); a signed one gives `sra`. A `u16` temporary keeps the target's
`srl; andi; sll; srl` and its own register. An inline `u16 swap16()` instead turns the `+` into `or` (worse).

Failed experiments that would otherwise be repeated:

- The fence around the palette `if` (alone, or with the global add): 4170 / 4270 (loop.c moves the arm's address
  computations out of the one-shot loop). Fences around `strcpy`, `swapNibblesInBuffer`, the other arm's add, or the
  whole fill: no change or worse.
- The palette arms still reuse the table's `$s0`/`$s1` (`%hi(count)`, `&table`) where the target reloads both after
  the call (about 940 of the remaining score). The fence ends the first cse pass's path (its notes), but cse2 runs
  after loop and ignores loop notes, and its path still follows the jump into the arm. Hypothesis: something ends
  cse2's path (a label with two uses, or a path it cannot follow) in the original.
- The palette store as `?:` (3705), inverted `if` (4155), `(tbl + n)->palette`: no gain.
- Wider swap rewrites (one-expression `SWAP32` macro, new function-scope temps): 2305-5045, all from a changed
  instruction count.

What is controlled evidence and what is one function:

One function; each row is a single edit judged alone against the previous best. Step 5's folding behaviour
(unsigned temp folded, `u16` temp kept) was seen on all three swap sites of this function.
