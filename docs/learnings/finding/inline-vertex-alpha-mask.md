---
title: Inlining a masked alpha component at the vertex store
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

One projected overlay stores a packed red/green halfword and then a blue/alpha halfword. The alpha component is an ordinary byte local. The original candidate masked it into a word temporary before the red/green store and read that temporary once in the blue/alpha store.

Inlining the alpha mask at its sole use while retaining the word cast lowered the full-function link-and-compare score from 50,466 to 50,456. The exact compiler and flags are SN64 GCC 2.7.2 as0001 with `-G0 -mips3 -O2 -mgas -meb -mhard-float`. The candidate retained its `0x1C0` frame and 11,814 instructions.

Applying the same simplification in a sibling overlay arm tied the parent score. The existing single-use inliner did not generate the nonliteral mask across the intervening store in this source. `inline_vertex_alpha_mask` checks that the two stores target the same known vertex record and that the alpha input cannot change between them.

The Rust fixture checks the rewrite and rejects a changed cursor, a volatile or escaped alpha local, and additional uses of the temporary. The linked result is an observation on one renderer.
