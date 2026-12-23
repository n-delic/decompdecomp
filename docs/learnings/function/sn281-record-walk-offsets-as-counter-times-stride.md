---
title: Offsets stepped beside a counter are the counter times the stride (SN GCC 2.8.1 record walk)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-23
---

A 106-instruction N64 function: two passes over a record table (stride 0xC) with a parallel u16 table, then a u16 list
loop setting or clearing a flag bit in 16-byte records. `sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300
-mhard-float -mfp64`, judged by the app's judge. Saved best: 145.

From the saved best, all four together gave 0: the loop bound reads its offset directly (drop a copy, 145 -> 85); drop a
copy of the pass counter (alone 235); `if (n != 0) { do { } while }` as `for` (alone 540, with the copy dropped 105);
both byte offsets stepped beside the record counter written as `i * 0xC` and `i * 2` (one alone 325 or 1162, both alone
600). The target's `move $t1, $s0` is then GCC's own hoisted copy of the offset it reduced.

A typed rewrite (record pointers, `for` loops written as `for (;; i++) { if (i < n) { ...; continue; } break; }`)
scored 5: the last row was `addu` operand order for the element address, fixed by `(Tile *) ((k << 4) + (s32) tiles)`
instead of `&tiles[k]` or `k + tiles`. It scored 0.

Failed: a plain `for (i = 0; i < n; i++)` (1310) and `if (i >= n) break;` (1205) rotate the loops; the target keeps the
test at the top. `prove_chain.py --families all` from the saved best (400 of about 1400 children) found no step.

One function; no compiler source was read.
