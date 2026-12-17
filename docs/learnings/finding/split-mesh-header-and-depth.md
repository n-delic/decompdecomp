---
title: Separating the mesh header and face depth
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A renderer kept its initial mesh-header pointer and later face
depth in an anonymous union. Splitting those disjoint phases into
a pointer local and a word local changed register allocation in
the palette and fog paths. The existing phase_storage_split repair
produced the same linked instructions with its generated local names.

With the sn-n64-272-0001 compiler and flags
-G0 -mips3 -O2 -mgas -meb -mhard-float, the original source scored
30,553 and the split scored 30,453. The frame stayed at 0x198 and
both candidates emitted 11,840 instructions. Twenty aligned
register rows became exact, including palette addition and the
fog comparison. Narrowing the minimum depth to a signed halfword
instead scored 132,623.
