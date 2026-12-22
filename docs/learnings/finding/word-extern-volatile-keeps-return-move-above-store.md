---
title: word extern volatile keeps return move above store
kind: finding
compiler: KMC GCC 2.7.2
evidence: verified
date: 2026-12-22
---

A 31-instruction N64 pad-button check that returns the pressed buttons and clears a word global, `-G0 -mips3 -mgp32
-mfp32 -O2 -g`. The target ends its hit arm with `move $v0,$s0; lui $at; sw $zero,%lo(G)($at); j L; nop`.

With a plain `extern s32 G;` GCC's reorg takes the return value's move into the `j` slot (score 160 whatever the
spelling: `s32` or `u16` return, a result local, a comma expression, an inline helper, `do { } while (0)`). With
`extern volatile s32 G;` the backward scan stops at the store: 0. The default flags without `-g` scored 550.

Failed: `*(volatile s32 *)&G = 0;` and a volatile array element build the address in a register (255).

Controlled: the declaration alone, on the otherwise unchanged source. One function. The match also passes an
uninitialised local as a second argument to a callee that takes none, as the target's `move $a1,$v0` does.
Rule `stored_narrow_extern_volatile` (decomp-repair #4574) now offers the word form.
