---
title: An in-place rotation of three matrix pairs through one shared float temporary (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 43-instruction N64 leaf, `void f(f32 s, f32 c, f32 *m)`, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. It rotates
three column pairs of a 3x3 float matrix (elements 0/6, 1/7, 2/8) by sine and cosine. The tell in the target: all three
"+" sums (`m[k] * c + m[k + 6] * s`) are computed into the same saved register (`$f24`), each stored before the next is
computed, while the "-" results each get a register of their own and are stored at the end.

The source change, and the measured result before and after (scores, the judge used):

m2c loads all six elements into temporaries first and stores each pair from them (`M = x*c + y*s; N = y*c - x*s;`):
812 in the isolated judge (`fast_judge.py`, the app's judge). The source is the textbook in-place rotation with one
function-wide temporary reused by every pair:

```c
f32 t;
t = m[0] * c + m[6] * s; m[6] = m[6] * c - m[0] * s; m[0] = t;
t = m[1] * c + m[7] * s; m[7] = m[7] * c - m[1] * s; m[1] = t;
t = m[2] * c + m[8] * s; m[8] = m[8] * c - m[2] * s; m[2] = t;
```

0 in the isolated judge and in the app. One user variable assigned three times is one pseudo, so the three sums share
its register and each store has to happen before the next assignment (hypothesis on the mechanism: not checked in the
dumps).

Failed experiments that would otherwise be repeated:

- Six locals loaded first, all stores after (or pair by pair): 987.
- A block-scoped temporary per pair (`{ f32 t = ...; N = ...; M = t; }`): 660. Three pseudos, not one.
- The shared temporary with the elements read into locals first (`x = m[0]; y = m[6]; t = x * c + y * s; ...`): 725.
  The reads have to be written inline.
- The saved best (445) read back a just-stored element in one pair: unfaithful, and not a start for the fix.
- decomp-repair main (bf8e7ba7): 142 children of 335 families on the m2c form, best 445; none reach it. Queued for a
  builder as repair request 1797912071-4d18 (rules cannot declare a fresh function-wide local).

What is controlled evidence and what is one function:

One function. The 660 versus 0 contrast (block-scoped versus one shared temporary, same expressions) is controlled.
