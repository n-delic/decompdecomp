---
title: a chunk loader's global argument loads after the nested call, and its remainder is taken in place
kind: function
compiler: sn-n64-272-0006 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 170-instruction N64 function that reads a word from ROM, switches on it (compressed, filled, raw and end chunks) and
checks a checksum after the end chunk. It is the game's own code, not SDK. The saved best was m2c's shape: 810 under build
0004 (`-O2`), 640 under 0006.

The source change, and the measured result before and after (scores, the judge used):

A plain rewrite from the target was 370 under 0006 at the first compile (1260 under 0004), and one more edit made it 0
(360 under 0004). From the saved best with its fences opened, under 0006 with the app's judge:

| edit | score |
|---|---|
| saved best, fences opened | 640 |
| `n = h(x); f(p, G, n);` for `f(p, G, h(x));` | 570 with an existing local, 270 with a local of its own |
| raw chunk as `for (i = 0; i < n >> 2; i++)`, then `n -= (n >> 2) * 4;` (without the first edit) | 665 |
| both | 100 |
| + the byte loop as `for (i = 0; i < n; i++)` | 0 |

- Nested, the compiler loads the global argument first and keeps it in a saved register across the inner call. The
  target loads it into `$a1` after the inner call returns, so the call's result was a statement of its own.
- `n >> 2` in the loop's test is what computes the shift again after the loop: `srl` once for the guard and the hoisted
  bound, once more for the remainder.
- The byte loop has its own `beqz $s1` right after the `if (n != 0)` that holds it. That is the `for`'s first test; the
  saved best had dropped it.

decomp-repair rules: `nested_call_argument_reload` (640 -> 270), then `word_copy_remainder_for` (270 -> 0).

Failed experiments that would otherwise be repeated:

- The remainder in a local of its own, `r = n - ((n >> 2) * 4);`, with everything else in place: 60.
- The byte loop as `if (n != 0) { do { .. } while (i < n); }` with everything else in place: 100.
- The loops alone, without the call edit: 665, worse than the start.
- `-O1` under 0006 with the finished source: 6151.

What is controlled evidence and what is one function:

One function. Each row was judged separately.
