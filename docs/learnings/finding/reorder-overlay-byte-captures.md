---
title: Scheduling overlay bytes around disjoint texture word updates
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected overlay filled an eight-byte texture record with halfword
writes and scaled individual bytes into local coordinates. Moving byte
0 before bytes 1 and 2, and moving byte 3 after the two later halfword
updates, preserved the halfword write order. Each of the reads at
offsets 2 through 7 still followed the write covering its byte.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
score improved from 35,535 to 35,485 in the same 0x1a8 frame. The loads
of bytes 0 through 3 and the load and store for the final halfword
matched the target exactly. The loads of bytes 4 and 5 still appeared
in the opposite order.

The `schedule_overlay_reads_after_word_updates` repair checks the
byte-addressed access macro, a plain scratch pointer and distinct
unescaped coordinate destinations before moving the reads.
