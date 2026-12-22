---
title: IDO -O2, a stored value masked again and the global's address kept in a register is a switch on the global just stored
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 45-instruction mode setter in an N64 puzzle game: a range check that prints two messages, then a store of the mode
to a `u16` global and a switch on it. The project's default level is `-O1`; this function is `-O2 -mips2`. The target
never loads the global, but holds its address and masks a value it has already masked:

```
addiu $v1, $v1, %lo(G); andi $v0, $a0, 0xFFFF
addiu $at, $zero, 1; beq $v0, $at, ...; sh $a0, 0($v1)
```

The source change, and the measured result before and after (scores, the judge used):

App's isolated judge, then recorded as exact by the app. The source is `G = arg0; switch (G) {`: uopt forwards the
stored value to the switch and masks it to the global's width.

From the closest saved attempt (`volatile` G, `switch (mode & 0xffff)`), score 30:

| edit | score |
|---|---|
| `volatile` dropped | 760 |
| `switch (G)` | 480 |
| `volatile` dropped, `switch (mode)` | 780 |
| both | 0 |

From m2c's draft (its early-return `!=` ladder, a word parameter masked into a local, two invented trailing
parameters), each a step the chain needs; the narrow parameter, the dropped arguments and `switch (G)` only pay off
together (865 -> 895, 1100 and 970 alone, 0 with all three):

| step | score |
|---|---|
| ladder with G and the local typed | 1325 |
| ladder written as the `switch` | 865 |
| `u16` parameter read directly, invented parameters gone | 780 |
| `switch (G)` | 0 |

The leftover `move $a1, $t6` in the entry is the first message's second argument: its text holds a `%d`, and the text
of the message in `default:` holds none, so that call takes the string alone. Passing the mode there too is also exact;
only the strings (`read_data`) say which is right. Without the first argument the function scores 570.

decomp-repair rules `ne_run_default_ladder_switch` and `stored_global_switch_subject` (#4154) do the ladder and the
last step; the parameter step is on the repair list (`parameter_width` and `parameter_copy_drop` each do half).

Failed experiments that would otherwise be repeated:

- `volatile` on G gives the address in a register and a score of 30, but the wrong order; it is a dead end.
- Passing `G` to the message in `default:` is 25 (the switch value moves to `$a1`).
- A `u16` parameter with m2c's local kept as a copy: 920.
- All library families on the 30 attempt (87 children, the pinned release): none improves.

What is controlled evidence and what is one function:

One function; the tables are single-edit measurements on it. That uopt forwards the store is read from the output,
not from the compiler's source: a hypothesis.
