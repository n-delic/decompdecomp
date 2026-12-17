---
title: Delaying a chained alpha assignment in one packet path
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A packet setup arm assigned the same alpha literal through three
targets. The last target was an unescaped byte local whose next read
came after packet setup. Moving just that assignment past the
independent setup stores kept the other two targets in the chain.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking
measured 32,931 before the change and 32,926 after it. The register
for a nearby alpha constant matched in the edited arm. Applying the
same rewrite to both packet paths of that triangle scored 32,936.
The locations need to be proposed independently.
