---
title: A four-case draw loop: -g, an unsigned switch subject, and two case arms paired the other way round
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 195-instruction N64 model drawer: two transformed points, a four-entry order array on the stack filled one way or
the other, then `for` over it with `switch (order[i])` and four arms (`if (scale[state->side] > 0.0f)` then three
calls). Compiler `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`.

The source change, from the searched best (1850 without `-g`, 780 with it; empty delay slots after `jal` and `jr ra`
are the `-g` tell):
- `u32 v; v = order[i]; switch (v)` instead of `s32 v` drops the `slti` the signed compare tree starts with (780 -> 40,
  the library's `unsigned_switch`).
- The first two arms had each other's labels for their byte offsets: `case 1:` reading `side[9]` and `case 0:` reading
  `side[8]`, where the target has `case 0:` with offset 8 first and `case 1:` with 9. Exchanging the labels and the two
  numbers, bodies in place, was exact (40 -> 0; decomp-repair rule `case_pair_label_subscript_exchange`).

A plain typed rewrite after a matched sibling drawer (records, `u32 order[4]`, arms in label order) was exact too.

Failed: reordering the two arms without the exchange scores worse (80), exchanging the two global symbols alone 80
(with the `u32` subject), and no family of the pinned library moved the 40. One function; the exchange is verified on
it only.
