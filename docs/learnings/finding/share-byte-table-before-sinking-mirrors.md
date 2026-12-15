---
title: share byte table before sinking mirrors
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

Four consecutive fog samples read the same byte table. The first two
samples initially read into wider scalars and immediately copied those
values to private byte members.

Sharing the table pointer, writing the first two samples directly into
their byte members, and filling the two scalar mirrors after the fourth
sample lowered the linked ROM score from 55,642 to 55,467. Exact
alignment in the measured 44-instruction fog window rose from 26 to 43
rows. The depth checks and four table reads keep their relative order.
The scalar values fit their original types and no code between the
samples reads the old scalar values or overwrites the byte members.

Sharing the pointer and reversing the first mirror alone scored 56,122.
Sharing the pointer and reversing both immediate mirrors also scored
56,122. The earlier registry offered 18 children across the relevant
families and none made the combined change.

The numerical result is an observation on one N64 function. Synthetic
coverage checks the full rewrite and rejects intervening uses and
volatile byte destinations.
