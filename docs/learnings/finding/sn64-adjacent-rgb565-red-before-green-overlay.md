---
title: Red-first RGB565 extraction improves a projected overlay decode
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-16
---

A projected overlay decoder read green, red, and blue from a captured RGB565 word. Moving the red assignment immediately before the green assignment kept the blue capture and all three color expressions intact.

The linked score improved from 50,837 to 50,822. A similar adjacent swap on a preceding input in the same arm scored 51,237, so the useful order depended on the individual capture site.

The Rust `decode_rgb565_red_before_green` family offers this swap for consecutive local captures that share a packed input and are followed by its blue extraction.
