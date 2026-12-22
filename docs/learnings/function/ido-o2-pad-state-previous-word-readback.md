---
title: A controller-state update whose registers follow from reading the stored previous word back and keeping the magnitudes in the flag word
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 195-instruction N64 leaf that takes a pad reading into a state record: previous, held and pressed words, fourteen
`if (now & BIT) { S->n++; } else { S->n = 0; }` hold counters, then two stick halfwords with a dead zone, clamps to
+-80 and a scale of `* 255 / 80`. Its profile said `-O1`, where the best C scored 13880. The target's `beql`/`bnel`, filled
delay slots and loads used at once say `-O2 -mips2`; there m2c's plain C scored 665 with every instruction right and
133 register rows.

The source change, and the measured result before and after (scores, the judge used):

- The profile, for this function only: 13880 -> 665 (the app's profile probe).
- `old = S->cur; S->pressed = (old ^ -1) & now; S->cur = now; S->prev = old;` written as
  `S->prev = S->cur; S->cur = now; S->pressed = (S->prev ^ -1) & now;`: 665 -> 130. The stores leave in the same
  order either way. The local takes `$v1`; the member read back stays in the temporary `$t6`, and every later
  temporary moves by two registers with it.
- The dead-zone tests' magnitude kept in `now`, which the flag tests are done with, and the member read in place of
  m2c's copy (`if (S->x >= 0) { now = S->x; } else { now = -S->x; } if (now < S->dead) ...`): 130 -> 0.

The isolated judge gave the scores; the app recorded the last as the match.

From the 665 C the edits measured: readback alone 130, magnitudes in `now` alone 1115, copies dropped alone 665,
readback + magnitudes 570, readback + copies dropped 130, magnitudes + copies dropped 555, all three 0.

Both steps are decomp-repair rules (#4504): `previous_word_stored_then_read_back` and `stick_magnitudes_in_flag_word`.

Failed experiments that would otherwise be repeated:

- `now` as a `u16` local: it moves to `$a2` (675). It has to be `s32`.
- `prev`, `pressed`, `cur` in that written order, reading `prev` or `cur` back: the same code as the local (665).
- The current word loaded after `prev` is stored (`S->prev = S->cur; S->cur = now = pad->button;`): the load comes too
  late (820).
- A separate magnitude local, as a ternary or an `if`/`else`, or the magnitude written inside the test: 130, the load in
  `$v0` and the magnitude in `$v1`.

What is controlled evidence and what is one function:

The edit table is controlled on this one function. That uopt gives a re-read stored member a temporary while a named
local takes a variable's register is read from the output here, not from a compiler trace.
