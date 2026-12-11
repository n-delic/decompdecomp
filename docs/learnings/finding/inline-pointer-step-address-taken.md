---
title: A pointer-step helper can leave its cursor in a stack slot
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: inline_pointer_step_helper, inline_pointer_step_helper_cursor_group
date: 2026-12-11
---

An N64 renderer captured a display-list packet and moved its cursor to
the previous packet. The draft passed the cursor by address to a static
inline helper that returned the old pointer and decremented the cursor.
The compiled packet setup stored temporary cursor values on the stack
where the target kept them in registers.

Substituting a direct typed post-decrement for the projected setup
cursor reduced the frame from 0x1E0 to 0x1A0 and the linked score from
233,295 to 229,166. The target frame was 0x190. Inlining the step at
every call site together scored 251,092. The repair generates one
candidate per cursor name and another for the complete matching set,
so the projected setup group can move independently of the other
packet paths.
