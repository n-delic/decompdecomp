---
title: Keep repeated projection-cache misses first and stage UV components
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: branch_polarity
date: 2026-12-11
---

An N64 renderer checks a validity byte for each vertex, computes the
projection on a miss, and copies a cached UV halfword on a hit. The draft
put thirteen hit arms first. Exchanging those arms as a group took the
linked-byte score from 373,824 to 360,279. The Rust branch polarity
repair generated identical C. The target lays out the miss path before
the short hit path in these repeated blocks.

The target also writes a full packed halfword for the first UV pair in
the native path, then reads the UV components as separate bytes before
the packet writes. Correcting the store width, preserving the byte
offsets, and staging the two paths' coordinate reads moved a later
candidate from 359,679 to 345,926. Staging the ordinary quad's fourth S
coordinate moved it to 344,538. These changes also grew the frame from
0x190 to 0x1d8. Capturing the scratch pointer did not improve the score,
and giving each case its own UV locals increased frame pressure.
