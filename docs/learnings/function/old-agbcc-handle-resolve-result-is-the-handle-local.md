---
title: old agbcc handle resolve result is the handle local
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 92-instruction GBA object setup, `old_agbcc -mthumb-interwork -O2`, resolves a 16-bit heap handle, then calls,
clears flag bit-fields and branches. The target loads both literal addresses, then the handle into `$r4` (kept across
the call), then the base, and reads the offset into that register (`ldrh r4, [r4]; adds r4, r4, r0`).

Source change, judged by the app's judge: with a `u16 *` handle, a `u8 *` base and a separate object pointer the
score was 30. Exact (0) with one `u32` local that is both handle and object (cast at every use), the slot's and the
base's addresses in pointer locals, the base read in `do { } while (0)`, a dead `if (p & 0x10000) base = 0;` and
`p += base`.

Measured apart from the exact source: without the address locals and the fence 330-340; without the fence 50;
without the dead test 10 (the library's `thumb_handle_resolve_bit16_guard` closes that 10 in one step); with a
separate object pointer copied from the `u32` 30. All library families from the 30 source stopped at 20.

One function; not a controlled test. Queued for the library as repair request 1798030087-b06c.
