---
title: SN64 allocates the low-halfword loop carrier apart from its entry guard
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-12
---

An N64 predicate increments a count when the state is odd and advances
the state with a 16-bit left shift followed by a 17-bit arithmetic
right shift. The initial left-shift guard and every parity and shift
operation depend only on the low halfword. The next state is still
tested as a signed word before the next iteration uses its low halfword.

All controls use
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

| Source shape | Score |
| --- | ---: |
| Word carrier and shared unsigned entry/step temporary | 15 |
| Separate entry guard and signed step result, word carrier | 25 |
| Narrow carrier with shared unsigned entry/step temporary | 10 |
| Narrow carrier, separate guard, unsigned wrapping count with signed return comparison | 0 |
| Narrow carrier, separate guard, signed count increment expressed through unsigned addition | 0 |

The bit-15-set states converge to the negative fixed point. They never
reach the return, and the target increment wraps. The two exact
controls express that wrapping in C so the count cannot overflow as
a signed addition. An unsigned shift of the carrier itself would
change this recurrence.
