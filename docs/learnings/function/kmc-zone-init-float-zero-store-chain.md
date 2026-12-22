---
title: Typed record loops and a float-zero store chain (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 racing game's table initialiser, 106 instructions, gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`. It has two loops
over `s16` counters. The first clears eight fields of 300 records of 0x6C bytes. The second clears five fields of 50
records of 0x34 bytes, then runs an inner loop of three that zeroes three `f32[3]` members at +8, +0x14 and +0x20.
The target addresses every field `lui $at; addu $at, $at, $index; sw ..., %lo(sym)($at)`. Its inner loop has three
pointers hoisted out of the loops (`&sym + 8`, `+ 0xC`, `+ 0x18`, then `+ j * 0x34` per outer step) and one
`mtc1 $zero, $f0` before the outer loop, with three `swc1 $f0` stores in the order c, b, a.

The source change, and the measured result before and after (scores, the judge used):

Scores are from `fast_judge.py`, confirmed in the app's judge.
- The saved best wrote each field as its own `extern char D_...[]` at the field's address, in m2c's do-while with a
  lagging index (`v0 = i; do { i += 1; off = v0 * 0x6C; ...; v0 = i; }`): 2095.
- Typed record arrays (`extern Rec D_80153350[]; extern Zone D_800E5A40[];`, `Zone` with `f32 a[3], b[3], c[3]`) and
  plain `for (i = 0; i < N; i++)` loops: 1430. That gave the three hoisted pointers at once. Each loop typed alone gave
  only 2085 or 1850.
- Inner stores in member order a, b, c: 830 (the first-used member becomes the hoisted base `$t2`).
- The three stores as one chain, `D_800E5A40[i].a[j] = D_800E5A40[i].b[j] = D_800E5A40[i].c[j] = 0.0f;`: 0. Hypothesis:
  separate `= 0.0f` stores are emitted `sw $zero`, but a chain's value is one SFmode pseudo that loop.c hoists into
  `$f0`. The chain stores its last target first, which gives the target's c, b, a order.

Library: decomp-repair rules `float_literal_store_triple_chain` (#4307, reverses the order) and
`float_literal_store_triple_chain_kept_order` (#4309, keeps it). From the typed source in c, b, a order, a greedy chain
took the reversing rule (600) and stalled, so both directions are needed. The typing step is on the repair list.

Failed experiments that would otherwise be repeated:

- `prove_chain --families all --max-judged 0` from the saved best reaches 230, only through scaffolding (a
  `__repair_fzero` float local, `add_0x18 = 0x18` constant locals). `indexed_symbol_records` types the first loop's
  stores but keeps the lagging-index do-while; with the other record families, no child improved on 2095.

What is controlled evidence and what is one function:

One function. The reason given for the `$f0` hoist is a hypothesis; it was not checked against loop.c.
