---
title: a constant-offset header byte read, then the cursor skip, written as three steps (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 114-instruction N64 vertex-colour decoder: a loop converting packed colours into 12-byte records, then a byte
stream of runs writing colours into 16-byte vertices.

Measured with the app's judge (saved draft 1501; 1341 with `-g`; typed rewrite exact):
- `b = q[4]; ... q = q + 5;` must be `q += 4; b = *q; q++;` (target `addiu 4; lbu 0(); addiu 1`); rule
  `indexed_load_cursor_skip_split` (decomp-repair #4837): draft 1341 -> 941 alone.
- `*arg2` is loaded in the prologue into a saved register and copied to the cursor after the first loop:
  `out = *arg2; ...; dst = out;` (645 without the copy).
- The colour's `(h >> 9) | 0x1F1F1F00` term: `... | 0x1F1F1F00 | (u16) (h >> 9)` gives the target's registers
  (the last 50).
- A `s32 color` store member lets the loop optimiser hoist the global record pointer's load out of the run loop;
  a `u8 cn[4]` member written through `*(s32 *)` keeps the reload.

Failed: `v |= ...` as a second statement (reassociates); a `do`/`if` form of the inner loop (16).
