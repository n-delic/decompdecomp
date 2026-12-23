---
title: A GBA object state setter: literal pointer loaded first, constant store above a counter step
kind: function
compiler: agbcc (old_agbcc) -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 36-instruction object state setter (old_agbcc -mthumb-interwork -O2): it sets a sprite's animation fields, stores a
timer constant, bumps a counter member, copies a byte of a fixed-address record and clears a global. The target keeps
the parameter in `ip`, loads the record's address (`ldr r3, =...`) before anything else, puts the timer constant in
`r1` and its member's address in `r0` (`movs r1, #0x10; mov r0, ip; adds r0, #0xe0`), then builds the counter's address
from `ip` again (`mov r1, ip; adds r1, #0xf8`).

The source change, and the measured result before and after (scores, the judge used):

From the saved best (915, app's judge): the literal-address pointer assigned as the first statement (740); then the
constant stored through a block local above `member++` in place of a fenced staged increment (0). Alone the second
edit gives 1010. A rewrite with typed records, a `static inline` SetAnim and a timer setter is also exact at once.
The families of the pinned library found no improving child (489 judged). Rules: decomp-repair
`literal_pointer_local_first`, `thumb_counter_bump_below_constant_store`.

Failed experiments that would otherwise be repeated:

Reading the record member directly (no pointer local) loads the address late (1570). A plain `member = 0x10; member++`
reuses one address register (`adds r1, #0x18`) and stays 915 or worse; a `u8` parameter inline for the copied byte
reads it too early (775).

What is controlled evidence and what is one function:

One function.
