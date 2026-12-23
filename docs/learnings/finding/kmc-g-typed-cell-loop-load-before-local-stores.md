---
title: KMC GCC -g: a pointer load computed before the local-array stores
kind: finding
compiler: gcc-2.7.2-kmc -g
evidence: observation
date: 2026-12-23
---

What the function looked like: a 175-instruction N64 loop over a 0xA0-byte record table that builds vectors in local
float arrays and calls vector helpers. gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g (its matched neighbours' profile;
the project default has no -g).

The source change, scored with the app's judge: the saved best 1352 (992 under -g). Under -g, in order: stack-array
pointer aliases written as the arrays (925); a second byte cursor at cursor+4 folded into offsets from the first (685);
the guarded do/while as a for loop (675); `height = y - link->obj->unk94;` moved up to sit before the stores into the
local float arrays (230); two store-order swaps (0). A plain typed rewrite with those orders was exact.

Failed experiments: prove_chain --families all from the saved best stops at 611 (400-variant cap); statement_slide gives
no child for the height move. adjacent_array_store_order finds both swaps once the height statement is in place.

Controlled: each score above is the same file with one edit added. One function only.
