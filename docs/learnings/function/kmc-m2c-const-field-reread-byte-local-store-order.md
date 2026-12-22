---
title: m2c's const on a field the setter stores lets cse merge the target's second load (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 (gcc-2.7.2-kmc) -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 38-instruction N64 setter (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`), the third of a family of twins. It
gets an object, stores a clamped byte from a global record into its halfword field 0x50, stores two callback
pointers at 0x58/0x5C, then reads a `u16` table and a byte table, both indexed by field 0x50, and stores the
results at 0x62, 0x52 (the halfword, twice) and 0x64 (the byte, sign-extended). The target loads field 0x50 twice
(`lh $v1, 0x50($a1); lh $a0, 0x50($a1)`) above the pointer stores and stores `sh 0x62; sh 0x52; sh 0x64`.
The m2c draft read the field as `M2C_FIELD(p, const s16 *, 0x50)` in both table reads, after the pointer stores,
and stored 0x64, 0x52, 0x62.

The source change, and the measured result before and after (scores, the judge used):

Three edits on the m2c best, scored with the app's judge (`fast_judge.py`, confirmed with `compile_and_diff`):
- drop `const` from the two field reads: 165 (alone)
- read the field into an `s32` local before the pointer stores, the first table read through it: 165 (alone);
  with the `const` dropped 20; with the `const` kept 155: the second load still never appears. A `const` memory
  read is RTX_UNCHANGING_P, so (hypothesis, from the effect, not read in `cse.c`) cse keeps the first load valid
  across the stores and reuses it.
- hold the table byte in an `s8` local where it is read and write the stores 0x62, 0x52, 0x64: 155 (alone); all
  three: **0**.
The matched twin's C (`*(s16 *)(p + 0x50)` spelling, `int i` read before the stores) adapted to this function's
constants was exact at once: look at `neighbours.py`'s 100%-similar twins before editing the draft.

decomp-repair `field_index_reread_split` (its third site, PR RetroReversing/decomp-repair#4093) writes all three as
one child from the m2c spelling, guarded on the target's load and store order; from the saved best it scores 0.
Neither the pinned library (`prove_chain --families all`) nor 0.6.1123's 69 `propose` children moved the score
before it.

Failed experiments that would otherwise be repeated:

- Moving the whole `M2C_FIELD(p, s16 *, 0x64) = (s16) (s8) T2[..];` statement below the two halfword stores: 1455
  (its load moves with it). Only the store moves; the read stays in place in a local.
- Store orders 0x52, 0x62, 0x64 (20) and 0x52, 0x64, 0x62 (30) with the byte local.

What is controlled evidence and what is one function:

One function, with the two earlier twins (matched from the `*(s16 *)` spelling) agreeing on the reread. The
`const` explanation is a hypothesis; the scores are measured.
