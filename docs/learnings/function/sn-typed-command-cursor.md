---
title: SN GCC schedules a typed command cursor beside a count initializer
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

The faithful baseline of an N64 command builder scored 110. Its
cursor is declared as a `void *`, and the next command consists of two
32-bit words. Accessing the cursor through a local `void **` reads it
once and advances it once by a complete command. The old postincrement
used a pointer-to-record-pointer cast to access the cursor object.
The explicit load and update access it through its declared type.

In the same block a GNU expression initializes the signed count. It
stages the unsigned left shift into a signed word, copies that same
word to the later-use local on both parity arms, and yields the
arithmetic right shift. Both arms assign the same value. Keeping this
form with the cursor update restored the target argument copy before
the shift and removed an extra move from the cursor update. The app
verified score 0 across 323 linked instructions. The two SDK calls and
their arguments were preserved. This is a combined observation for
the particular use of the shifted count and the neighboring cursor.
