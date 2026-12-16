---
title: Staging unscaled overlay blue improves a compact renderer frame
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-16
---

A projected renderer carried an alternate frame in scratch with the same face-depth and color values. The alternate moved several raw face minima into an existing union field after its header-pointer use ended. It also reused texture and shade locals within a native arm and used an equivalent direct comparison after updating each running depth maximum. A released repair put an overlay vertex's T store before its S store.

On that source, extracting the unscaled blue channel beside red and green and shifting it at its original use site improved the linked score from 51,016 to 50,666. The saved source before the combined search scored 50,692 with a 0x1c8-byte frame. The alternate used a 0x1c0-byte frame. Transferring the texture-store swap by itself to the saved source scored 50,702. Transferring the early blue capture by itself scored 78,703 and grew the frame to 0x1e8.

Keep viable alternate frames while testing otherwise equivalent scalar representations. Compare the new operation against its own parent, then remove unrelated source changes and re-link the complete combination against the saved source. In this case the projection record spelling, an empty statement block, and an unrelated texture temporary could all be restored with the same 50,666 score.

The Rust `stage_unscaled_overlay_rgb565_blue` family retains the original halfword temporary for both stages. It requires the packed source to keep its value across the move and the temporary to have no intervening read.
