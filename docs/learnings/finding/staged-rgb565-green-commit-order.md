---
title: Delaying the staged RGB565 green assignment past blue
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

In one projected triangle arm, the green channel is first decoded into an unsigned word. The next two statements copy that result into a halfword and decode blue from the same RGB565 input. The assignments write distinct ordinary locals and the blue expression does not read the green destination.

Moving the green halfword assignment after the blue calculation lowered the full-function link-and-compare score from 50,596 to 50,466 with `-G0 -mips3 -O2 -mgas -meb -mhard-float`. The candidate frame stayed at `0x1C0` and its instruction count stayed at 11,814. All 34 aligned rows in which the original used S7 and the preceding candidate used S6 became equal. This includes fog alpha operations in other arms.

A related delay of the green assignment in another arm scored 50,646 on the same parent. The result depends on the allocation context. `delay_rgb565_green_commit_past_blue` offers the three-statement reorder only when the packed input is shared and the destinations are disjoint.

The Rust fixture checks the source shape and rejects a different packed word, aliases, and volatile or macro-managed locals. The linked result is an observation on one renderer.
