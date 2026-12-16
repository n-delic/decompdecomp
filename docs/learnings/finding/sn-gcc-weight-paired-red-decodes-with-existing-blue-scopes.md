---
title: weight paired red decodes with existing blue scopes
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

Two projected triangle arms already had one-shot scopes around
the blue decode before shade scaling. Giving the red decode in
each arm its own `do { ... } while (0)` scope lowered the linked
score from 51,769 to 51,764. The app recorded the result.

The extra scopes preserve the decoded values and execute each
assignment once. They are register-allocation scaffolding.
Weighting just one red decode tied. The green and
combined decode forms regressed for either arm individually.

The repair pairs the red assignments only where the RGB565
triple already contains a scoped blue assignment. The linked
result was observed on one renderer.
