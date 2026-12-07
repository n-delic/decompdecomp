---
title: A lone jr ra; nop after a complete return is an empty function, not C to write
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1
evidence: observation
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:
An N64 display-list helper (79 instructions, seven RDP commands appended through the gfx cursor), SN GCC 2.7.2
`-G0 -mips3 -O1`. Its extent ended `jr $ra; sw $a0,4($v1)` (the real return, store in its delay slot) followed by
a second `jr $ra; nop`. The only differing rows were that extra pair: score 200 for about a day, with several agents
re-reading boundary evidence and leaving notes instead of acting.

The source change, and the measured result before and after (scores, the judge used):
No source change. `split_function(function=..., at=<address of the second jr>)` made the pair a 2-instruction
function of its own (`void f(void) {}` at -O1 is exactly `jr $ra; nop`), and the saved best judged 0 in the app
at once. `get_boundary_evidence` now names this shape in its diagnosis with the split call to make.

Failed experiments that would otherwise be repeated:
All 200, measured with fast_judge: a fifth parameter (the caller passes five), a trailing `return;`, the body in
`do { } while (0)`. A guard `if (arg0 != -1000) { ...; return; }` gave 865. A compiler emits one epilogue per
function, so no C spelling adds a second bare return after the filled one.

What is controlled evidence and what is one function:
One function. The rule (a body never reaches a bare return after its own filled return) is general to the GCC
builds here; a C repair family cannot express it because the fix changes the function's extent, not its source.
