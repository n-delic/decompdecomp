---
title: Exchanging vertex alpha sources across rendering passes
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

Two base-packet setup branches assigned the same byte default to the first and second vertices. The first alpha was available both as a byte member and as a widened scalar. The overlay pass could resample the alpha values and refreshed the scalar mirror before writing its first vertex.

Reading the first vertex's byte member in the overlay restored the target byte load, but changed base-packet register allocation. Reading the equal first scalar for the second base vertex restored the two affected constant loads. Once both alpha changes were present, staging the signed halfword for the second overlay vertex and negating it at its final store restored the target depth-load register. The staged local was private and was overwritten before any further use.

With SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked score was 42,237 before these changes, 42,441 with the overlay alpha change alone, 42,311 with both alpha changes, and 42,106 after moving the depth negation. The frame remained `0x1D8`. Moving the depth negation alone tied at 42,237. An independent compile reproduced the combined score and diff rows. These measurements cover one renderer.
