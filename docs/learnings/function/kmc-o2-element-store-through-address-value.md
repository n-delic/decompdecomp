---
title: KMC GCC -O2 racer-slot updater, per-field symbols as one record array and one element store through the element's address
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 425-instruction N64 function (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile) with seven
parameters (`s16, s16, u8, u8, s32, void *, u8`; the last at `0x7B($sp)`) that loads, shows, hides and resets one
racer's entry in a table of 0x3C-byte records. The app had one symbol per field (bytes at +0..+4, a slot pointer at +8,
eight words at +0xC, bytes at +0x2C/+0x2D, a word at +0x30, floats at +0x34/+0x38), and m2c read each at the same byte
offset `arg0 * 0x3C`, with the first field declared a scalar `u8` (so `*(s32 *)(D_800EAE00 + off)` added the byte's
value: wrong C). Saved best: 13719.

What named the source:
- `addu $s4, $a2, $zero` with no extension at entry and `andi $a1, $s4, 0xFF` before every call: `u8` parameters passed
  to unprototyped callees (m2c had `s8`).
- `addu $s6, $a0, $zero` beside `sra $s2, ..` at entry, and the extension and `i * 0x3C` recomputed after the switch's
  join: an `s16` parameter used directly in every `G[racer].field`, with no record pointer local (cse works per extended
  block).
- `lui $a2; ori $a2` of a float right before the call: a prototyped `f32` third parameter (`scaleMatrix3x3`).
- one store of the reset, `addiu $s0, $s0, -0xC; addu $s0, $s1, $s0; swc1 $f0, 0x38($s0)`, where every other field
  store is `lui $at; addu $at, $at, $s1; s.. %lo(..)($at)`: that one store's address was a value in the source.

The source change, and the measured result before and after (scores, the judge used):

App judge through `fast_judge.py`, the last confirmed with `compile_and_diff` (matched):

| step | score |
| :-- | --: |
| saved best (m2c draft) | 13719 |
| `u8` parameters alone / stray fourth argument dropped alone / both | 12487 / 13519 / 12287 |
| typed rewrite from the target: one record type, `extern R D_800EAE00[];`, `D_800EAE00[racer].field` everywhere, `u8` parameters, unprototyped callees, `f32 mtx[3][3]` | 1760 |
| the colour row as `gPlayerColorIds[mode][model]` (the symbol at its own address, not `D_..D0[mode][model + 1]`) | 1160 |
| `rear = -1.0f` (the first of the two `-1.0f` stores) as `(&D_800EAE00[racer])->rear = -1.0f;`, or through a pointer local set to `&D_800EAE00[racer]` | 0 |

The last step: GCC 2.7.2 expands a member of an array element used as an lvalue as one address with the symbol folded
into `%hi`/`%lo`; the element's address taken as a value is computed into a register, and cse rewrites its symbol load
from `$s0`, which still holds `&D[0].a` from the `memset(D[racer].a, 0, 0x20)` argument just before (so `$s0` is a saved
register and becomes `$s0 - 0xC`). decomp-repair rule `element_store_pair_address_first` (#4800) offers it from the
1160 state (its four children: 1180, 1180, 1125, 0). The record-array rewrite is request 1797993352-4d2d. Sibling: the
record-pointer form for `G.arr[i].m`, docs/learnings/function/kmc-o2-global-record-element-store-through-record-pointer.md.

Failed experiments that would otherwise be repeated:

- Every element store written through the address: 8028; only the stores after the `memset`: 4970; the second `-1.0f`
  store (`front`) instead: 620; the first `-1` byte store: 1125.

What is controlled evidence and what is one function:

One function. Each row changes one thing from the row above and is judged by the app's judge; the cse explanation is a
hypothesis read from the target's code, not from a dump.
