---
title: Keep one clipped lower bound across switch arms
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: share_switch_clipped_bound
date: 2026-12-12
---

An N64 renderer recomputed two clipped depth bounds in each switch arm
and tested the lower bound again after projecting a face. The draft
used a separate lower-bound local in each arm.

Reusing one lower-bound local moved the linked score from 183,694 to
179,537. The compiler allocated the main mesh cursor to the target’s
callee-saved register after that change. Leaving the lower bound private
in one triangle arm reached 178,447. The split should only be tried
where each merged arm sets its lower bound before reading it.
