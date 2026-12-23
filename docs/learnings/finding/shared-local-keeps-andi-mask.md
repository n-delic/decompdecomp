---
title: One local for a call's byte and a later packed value keeps the andi 0xff and frees $v1's order (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc
evidence: controlled
date: 2026-12-23
---

A 134-instruction N64 bitmap drawer, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. A loop reads a byte and passes
it to a fill call; the target has `lbu $v1` then `andi $a1, $v1, 0xff` before the `jal`, and a saved copy in `$a3`.

A `u8` local, or a word local set once, loses the `andi` (combine knows the upper bits) and the byte lands in `$a1`.
One `s16` local used for the byte (`v & 0xFF` at the call) and, in a later loop, for the packed pixel
(`v = (p[0] << 4) | p[1]; *dst = v; dst++;`): exact. An `s32` local scored 50 there.

Also in the same function: `x = (s32) (a * k) - 0x20;` for a pair of locals converts into `$v0` first; the two
conversions and then `x -= 0x20; y -= 0x20;` convert straight into the saved registers (decomp-repair
`converted_pair_offset_deferred`, 255 -> 0).

Failed: passing the saved copy as a fourth argument (10, and not faithful), `do {} while (0)` around the load,
value types alone without the second use. The controlled part: each of the two edits was undone on the exact source.
