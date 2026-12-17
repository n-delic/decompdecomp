---
title: Exchanging the first two projected base T temporaries
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

The existing exchange_overlay_shared_uv_carriers repair exchanged
the first two T temporaries in a projected base draw. Each value
remained the original texture byte scaled by 16 and reached the
same vertex. The capture and store order stayed the same.

With -G0 -mips3 -O2 -mgas -meb -mhard-float the independently
linked and recorded score improved from 35,898 to 35,888. The
stack frame stayed at 0x1a8. Reusing a texture coordinate from a
different draw path had instead increased the score.
