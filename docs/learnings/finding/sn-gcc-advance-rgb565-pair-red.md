---
title: Move an RGB565 red extraction before the preceding green
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

One overlay extracted green from an adjacent packed color before extracting
red and green from its current packed color. Moving the current red
assignment up by one statement improved the isolated linked score from
58654 to 58624. Moving that same assignment two, three or four statements
earlier regressed.

The alternate schedule keeps the other green between the current red and
green. It requires distinct ordinary local bindings for the two moved
destinations and their inputs.
