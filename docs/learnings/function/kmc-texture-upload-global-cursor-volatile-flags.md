---
title: A texture upload on a global cursor, its flags global volatile and its cached corner one s64 (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-23
---

A 1,693-instruction N64 texture upload, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2` (the function's own profile): an `if`
chain on a format halfword, then on a size halfword. Each of nine arms tests a corner word and writes a tile-load or a
block-load run through a global display-list cursor. m2c's draft has four shared tails with carrier locals. It is the
global-cursor case of [the composite loads per arm](kmc-texture-setup-composite-loads-per-arm.md).

| source | score |
|---|---|
| m2c's draft | 99130 |
| every packet a `{ Gfx *_g = G++; ... }` block, every load written whole in its arm | 1460 |
| the mode choice as two `if`s, not a nested conditional expression | 335 |
| the two mask locals `u16` (`andi $v0, $s1, 0xffff` before the `+ 1`) | 230 |
| the flags global declared `volatile` | 0 |

The last two are independent: `volatile` without the `u16` locals is 105, and m2c's `(x & 0xFFFF) + 1` on a word local is
as good as the `u16` local.

What decided each:

- **Two loads of one global in one block** (`lw $v0, G; lw $v1, G; andi $v0, 1; andi $v1, 0x801c`) with no store or call
  between them: cse always reuses the first load of a plain global. Eight spellings of
  `if (G & 1) m = 0; else m = 1; if (G & K) m = 1;` gave 230 to 950; with the declaration volatile the first was exact.
  decomp-repair's `reloaded_extern_volatile` finds it.
- **`sra $a0, $a1, 31` compared with one word and `$a1` with the next** is one `s64` global compared with a signed word.
  As two word globals the source scores 50 (register rows only: the value is read from its reload register instead of
  copied to a pair first). `*(s64 *) &G` is as good as the declaration; the comparison alone gives 15, the store alone
  35, both 0. decomp-repair rule `sign_extended_word_pair_doubleword` (#5083).

The first step is on the repair list (1798039275-8a5d, with 1798038393-0e40): no family copies the tails into the arms.
