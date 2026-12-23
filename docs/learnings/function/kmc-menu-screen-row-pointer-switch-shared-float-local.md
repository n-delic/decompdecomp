---
title: a switch on an indexed row's member through a row pointer, and one float local for both blocks (KMC GCC 2.7.2 -O2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

A 509-instruction N64 menu screen: an init block that spawns slots and sets up two 0x174-byte records, two
switches that look up assets, a counter that drives two smoothstep slides, and a button that tears it all down. The
saved best was m2c's draft at 15981. A typed rewrite from the target (float literals for `rotateMatrixY`'s and
`rotateVectorPair`'s first argument, the records, the slot table as 8-byte pointer rows, a fifth argument for
`findAssetByName`) judged 2193 at the first compile. Then, each step judged with the app's judge:

- An unused `f32 mtx[9];` before the out-parameter `u16 id;` (passed as `&id`), and the look direction as three
  scalar globals: 1405. The frame is 0x80 with `id` at 0x40, so 0x28 bytes below it are never touched; a matched
  sibling in the same file declares `f32 mtx[9]` (and uses it).
- `dir = &D_800E3FA4; *dir = -0.6f; buildLookBasis(.., dir);` (the target stores through the argument's register),
  and each `a = b = lit;` chain written `b = a = lit;` (the inner target is stored first): 715. The library reaches
  the pointer itself (`symbol_address_local`) but not the chain order, now decomp-repair `float_literal_chain_order`
  (395 -> 105 from the library's own best).
- The colour table as a pointer to its 0xC0-byte rows instead of `s8 *` (field 0x14 is row 0's): 105, which the
  library finds (`byte_pointer_record_view`).
- One `f32 s` written in both smoothstep blocks, `s = t * 3.0f * t - 2.0f * t * t * t;`, where the first block had
  the expression inline: 40. The `sub.s` result is `$f6` in both blocks in the target and `$f2` in ours; written in
  both blocks, `s` lives in two basic blocks, so (a hypothesis consistent with the rows) global-alloc colours it after
  the block constants took `$f0`/`$f2`/`$f4`. On the repair list (needs liveness).
- `row = &gColorLookupTable[gDisplayMode]; switch (row->kind)` for `switch (gColorLookupTable[gDisplayMode].kind)`:
  0. Written out, the sum lands in the index's register (`addu $v0, $v0, $a0; lhu $v1, 0x4C($v0)`); through the
  pointer, in the table's (`addu $v1, $v1, $v0; lhu $v1, 0x4C($v1)`), as in the target. decomp-repair
  `switch_element_member_row_pointer`.

Failed experiments that would otherwise be repeated: for the last read, `(T + i)->m`, `i[T].m`, a cast index, byte
offsets with `* 0xC0` or `sizeof`, and a local for the member's value, the table or the index all stayed at 40 (they
compile identically). Taking the spawned slot through a local, and the first record through a pointer local, changed
nothing at 715.

What is controlled evidence and what is one function: every score is one function, judged by the app's judge; the
compiler reasons are hypotheses read from the rows, not traced in the dumps. The match keeps the unused `f32 mtx[9]`
as frame scaffolding.
