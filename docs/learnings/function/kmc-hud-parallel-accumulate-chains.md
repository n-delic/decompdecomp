---
title: kmc hud parallel accumulate chains
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 101-instruction N64 HUD sprite placer (two screen coordinates built from a scaled record field, a scaled argument,
the half screen size and an offset), KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (neighbours' profile).

The source change: two `s32` locals, each built by compound statements (`px = a; px += b; px += c; px += d;`), written
in turn (px, py, px, py). Judged 0 by the app's judge. The same statements with all of px first, then all of py:
5190. The machine draft scored 4448 under `-g`; it also lacked two stack parameters that are passed but never read
(the callers pass ten arguments, the draft numbered them arg8 and arg9 with nothing before them).

Failed experiments that would otherwise be repeated: one nested expression per coordinate (3800 to 5600) and reusing
`px`/`py` for the first truncation only (2635), where the sprite pointer was moved out of `$a0`.

What is controlled evidence and what is one function: one function. The rewrite is the rule
`parallel_accumulate_chains_interleave`.
