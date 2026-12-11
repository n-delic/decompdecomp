---
title: Byte offsets in typed graphics cursor drafts
kind: finding
compiler: SN GCC 2.7.2 (-G0 -mips3 -O1 -mgas -meb -mhard-float)
evidence: observation
date: 2026-12-11
---

An N64 display-list builder's draft declared its external cursor as a `Gfx *`. It loaded the cursor into an `s32 *` temporary, published the temporary plus eight and wrote two 32-bit command words at byte offsets zero and four. With `sn-n64-272-0001` and the flags above, a temporary plus eight advanced 32 bytes. The original code advanced one eight-byte record.

The Rust repair requires the SDK's two-word `Gfx` layout, the draft's byte-offset macro and all uses of the temporary within a single packet. It retypes the temporary to `Gfx *` and advances it by one record. The resulting source publishes the cursor before writing the two original words. [decomp-repair #2925](https://github.com/RetroReversing/decomp-repair/pull/2925)

An independent replay of the generated child with the original linked-ROM judge scored 62,497 from a reproduced 70,837 baseline. It corrected 57 source advances. The rendered diff showed 65 stale 32-byte advances before the repair and nine afterward. The result is a partial recovery from one draft.

An isolated manual typing pass scored 61,302. It also handled sites with pointer-valued payloads or a shared continuation, where the Rust matcher requires more evidence. Synthetic tests check the emitted source and exercise incomplete packets, escaping temporaries, qualified and shadowed cursors, incompatible layouts and hidden uses through token pasting.
