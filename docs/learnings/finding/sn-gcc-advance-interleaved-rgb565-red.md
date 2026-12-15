---
title: Keep a packed RGB565 pair together after green-first scheduling
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

An overlay already extracted green before red for one packed input. Its
other packed input's green assignment preceded that pair, with the other
red assignment after it. Moving the other red assignment immediately
before its matching green reduced the isolated linked score from 58674 to
58664. The green-first pair retains its order.

Moving the other red farther back into the preceding color's channel
extractions regressed. The repair keeps both inputs and the four outputs
distinct and uses this schedule only for ordinary scalar bindings.
