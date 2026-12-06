---
title: unk word table index scaled twice
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

An 18-instruction N64 leaf that sums four words of one row of a word table (`row = halfword global`,
`sum += t[row * 4 + i]`, `i` from 0 to 3). KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's own profile.
The target recomputes `(row * 4 + i) << 2` each pass (no strength-reduced pointer).

The source change, and the measured result before and after (scores, the judge used):

m2c wrote `*((((row * 4) + i) * 4) + (&sym + 0x59))` with `extern M2C_UNK sym`: the byte-scaled index is added to
a four-byte pointer, so C scales it again (`sll 4` against the target's `sll 2`). Dropping the `* 4`:
`*(((row * 4) + i) + (&sym + 0x59))` is byte-identical (app judge 150 -> 0). A flat `s32 *` table indexed
`row * 4 + i` matches too; a two-dimensional `s32 (*)[4]` index scored 785 (GCC strength-reduces it to a pointer
step). decomp-repair family `scaled_offset_unk_base_descale` now proposes the descaled child.

Failed experiments that would otherwise be repeated:

- No other library family fixed the draft (every family's children judged: best 150).
- `unk_symbol_byte_offset` does not fire on `+ (&sym + K)` (a parenthesised base).

What is controlled evidence and what is one function:

One function; the double-scaling rule is plain C pointer arithmetic.
