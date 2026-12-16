---
title: Reversing color stores inside an inline vertex helper
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A native quad renderer writes the packed red/green and blue/alpha halfwords through a static inline helper. Its only call supplies the addresses of the two distinct fields of the same output vertex. Each packed value depends only on scalar arguments passed by value. The compiler is SN64 GCC 2.7.2 as0001 with `-G0 -mips3 -O2 -mgas -meb -mhard-float`.

Swapping the two stores inside the helper, so red/green is written first, lowered the full-function link-and-compare score from 50,606 to 50,596. This left the helper interface and call site intact. `reverse_inline_vertex_color_stores` tries the same change when it can verify the helper and both destination fields, and the existing adjacent-store repair continues to cover direct stores in the renderer.

A separate projected-shade experiment produced a lower score while leaving a temporary uninitialized when full lighting skips the clamp. That experiment was rejected. Initializing the shade on both paths preserved its value but did not improve the parent score.

The Rust fixture checks both store orders and rejects unknown or repeated callers, volatile or shadowed output pointers, destination aliasing, and macro substitutions. The linked score is one observed improvement on an 11,875-instruction renderer. The candidate frame remained 0x1C0.
