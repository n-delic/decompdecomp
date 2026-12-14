---
title: Keeping a native quad's last S coordinate in a case-local halfword
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

In one native quad case of an N64 renderer, the fourth vertex's S
coordinate came from the high byte of a packed texture word scaled by 16.
The coordinate used a signed-halfword local shared with other switch
cases. Giving this case its own signed-halfword local reduced the live
byte score from 60,449 to 60,314 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.

The change affected only the binding used for that S coordinate.
Its extraction, its store, and the adjacent T extraction and store
kept their order. Before the change this S coordinate used a stack
slot that the target used for a color component.
