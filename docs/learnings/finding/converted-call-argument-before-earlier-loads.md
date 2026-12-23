---
title: converted call argument before earlier loads
kind: finding
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
An N64 open and close state machine of 136 instructions, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. One call passes a u16
member first and a float converted to u32 second. The target runs the whole conversion before it loads the member
into `$a0`.

The source change, and the measured result before and after (scores, the judge used):
`x = f(p->a, (u32) (p->k * K) & 0xFFFF, c)` loads `p->a` first; `t = (u32) (p->k * K);` on the line before, with
`t & 0xFFFF` as the argument, matches the order (200 and 0 with the rest of the function equal, app judge). The second
change was a compare `state < 3` of a u16 member that the target makes signed (`slti`): read the member into an s32
local first. decomp-repair covers both: `converted_call_argument_local` and `temporary_hoist_block`.

Failed experiments that would otherwise be repeated:
`if ((s32) p->state < 3)` on the member itself still compiles to `sltiu`.

What is controlled evidence and what is one function:
One function.
