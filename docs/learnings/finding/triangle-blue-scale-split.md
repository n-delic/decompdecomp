---
title: Splitting the raw and scaled blue values in a projected triangle
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected triangle reused each decoded blue halfword for its scaled result. The second blue could keep its raw input through scale and publish through the first blue's former local. Initializing that destination from the raw value before the optional scale preserved the unscaled path. The first blue moved to a signed halfword, and the later texture coordinate that had used that halfword moved to an otherwise unused coordinate local. The packed color store still used the original unsigned halfword bits.

With SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked score went from 41,317 to 40,969. The frame remained `0x1D8` and the number of aligned exact rows went from 9,958 to 9,986. Exchanging the two blue locals without keeping the raw second input separate scored 44,716 in this triangle. An independent compile reproduced the 40,969 score and every diff row. These measurements cover one renderer.
