---
title: element pointer locals in an inner loop decide which addresses GCC 2.7 hoists out of the outer loop
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function looked like: an N64 game's controller service thread, a `while (1)` around a message `switch`, with a
counted inner loop that copies the pad data: `if (!(stat[i].err & 8) && pad[i].button != 0xFFFF) out[i] = pad[i]; else
{ zero out[i] }`. Two rows stayed wrong at 80: the target builds the pad array's address as `lui $v0; addiu $a3,$v0,%lo`
in the inner loop's preheader where ours had `la $a3` (`lui $a3; addiu $a3,$a3`), and a later volatile store's high part
was `lui $v1` next to its `li` in the target and `lui $t2` (a reload's register) in ours.

Why (the `loop` dump, `passes.py`): the outer loop's `move_movables` hoists an invariant only while
threshold * savings * lifetime >= the loop's insn count, and the threshold falls with every register already moved, so the
first invariants in insn order win. With `pad[i]` read by the check and by the copy, CSE shares one non-replaceable giv whose
final value is a second use of the address (savings 2), so the outer loop hoisted it; reload then rematerialised it as `la`,
and the hoist forced the later store's `high` along with it (`move-insn forces N`). A hoisted high part that gets no hard
register comes back as `lui $t2` at each use: that is where the `lui $t2` spellings in this game's functions come from.

The source change, and the measured result: element pointer locals at the inner loop body's head, in the order the body
first reads the arrays, `st = &stat[i]; p = &pad[i]; if (!(st->err & 8) && p->button != 0xFFFF) out[i] = *p;`: 80 -> 0
(exact, applied per function). `p` alone, set before the `stat[i]` read, makes the giv replaceable but puts the pad address
first, so it is still hoisted: 10 (the `la` row only). `p` set inside the condition (`(p = &pad[i])->button`): 80. Reading
`stat[i].err` into a `u8` local first, then `p`: also 0.

Failed experiments that would otherwise be repeated: `&pad[0]` as the call argument, the `(u16)` cast on the compare, array
bounds on the externs, separate counters for the two inner loops (425), nested ifs or `else if` for the zero arm (1600-2100).

What is controlled evidence and what is one function: one function, exact in the app's judge; the threshold reasoning is
read from its loop dumps (lifetimes 45 and 48 against a 313/329-insn outer loop).
