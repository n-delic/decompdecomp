---
title: SDK display-list macros' block-local _g decide IDO -O1's load order
kind: function
compiler: IDO 5.3 -g3 -O1 -mips1
evidence: verified
date: 2026-12-22
---

A 150-instruction N64 texture loader (IDO 5.3 `-g3 -O1 -mips1 -G 0`): `gSPTexture`-style command, then (when the texture
changed) a copied and rebased display list with a `gDPLoadSync` in the middle, written with `Gfx` u64 copies
`(++gfx)->force_structure_alignment = (++src)->force_structure_alignment;`.

- With the macros' `Gfx *_g` declared at the top of the function, two copies load `gfx` before `src` where the target loads
  `src` first and stores `gfx` first: 630. No spelling of the copy statement changed that (casts, `u64 *`, separate `++`
  statements, comma forms, struct copies: all 630 or worse).
- The SDK macros' own block-local temporary, `{ Gfx *_g = (Gfx *)(gfx++); _g->words.w0 = ...; _g->words.w1 = ...; }`: 0.
  `prove_chain.py --families all` found it in one step (`declaration_scope_sink_all`).
- The u64 record copy (`force_structure_alignment`) is what gives the target's `lw 4; lw 0; sw 4; sw 0` pairs; a union or
  struct copy goes through `$at` under IDO 5.3 (1775).

App's judge (fast_judge), one function.
