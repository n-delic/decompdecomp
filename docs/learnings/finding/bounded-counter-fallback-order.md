---
title: Keeping fog alpha allocation stable while widening a loop test
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A renderer guarded a countdown with a positive signed-halfword count. The loop decremented the count once per iteration, so comparing the full counter at the latch preserved the original signed-halfword comparison. In the same loop, the fallback initialized four distinct local alpha values with the same literal. Moving one record member's write ahead of two scalar writes preserved the fallback result.

With SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`, widening the latch alone raised one candidate's linked score from 43,477 to 126,728 and its frame from `0x1A8` to `0x1D0`. The allocator dump showed a byte value's live length dropping from 5,166 to 5,165 instructions. With 152 references, its integer priority rose from 2,059 to 2,060. It took the frame-pointer register, spilling five scalar values that previously shared that register across disjoint regions.

Pairing the wider test with the reordered fallback kept the smaller frame and improved that candidate to 43,387. On a second source layout the same pair improved 43,326 to 43,236, kept a `0x1D8` frame, and changed the emitted instruction count from 11,829 to 11,828.
