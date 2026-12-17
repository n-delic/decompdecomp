---
title: Unwrapping adjacent overlay vertex payload assignments
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected overlay wrote its two texture fields, captured the next
screen pointer, and wrote its red and green field in adjacent
single-iteration blocks. Removing the wrappers preserved the evaluation
order of all four assignments. Removing only the redundant nested
wrapper gave the same score as the original.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, removing the wrappers
together improved the independently linked score from 34,398 to 34,301.
The input depth load, next screen pointer load and negation matched
their target rows. The frame remained 0x198.

The `unwrap_overlay_payload_stores` repair checks that each wrapper
contains only the expected assignments and that the first wrapper
starts a standalone statement.
