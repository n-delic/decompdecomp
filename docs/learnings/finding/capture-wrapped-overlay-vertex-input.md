---
title: Capturing a projected vertex inside an unconditional store wrapper
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected overlay emitted its texture and red-green fields inside literal single-pass `do { ... } while (0)` wrappers. The next transformed vertex pointer could be captured inside the first color store's wrapper and reused for that vertex's x, y and z reads. The intervening stores went through a separate output cursor.

With SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked score improved from 42,548 to 42,473. Both candidates emitted 11,828 instructions with a `0x1D8` frame. The pointer load moved earlier, and the weighted score improved while the count of exactly aligned rows fell by two. An independent compile reproduced the score and the diff rows.

The earlier pointer-capture rule recognized an unwrapped color store with a later depth read. It produced no child for this overlay. The extended rule checks that every matched store wrapper is complete and has a literal zero condition. This linked measurement is from one renderer.
